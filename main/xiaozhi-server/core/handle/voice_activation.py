import asyncio
import json
import math
import re
import secrets
import time
import uuid
from functools import partial

from config.voice_activation import prompt as _prompt, speech as _speech
from config.voice_activation_flow import load_flow

from core.providers.tts.dto.dto import ContentType, TTSMessageDTO, SentenceType
from core.utils.provider_failover import (
    TTSAudioProbe as _TTSAudioProbe,
    failover_timeout as _failover_timeout,
    mark_current_failed as _mark_current_failed,
    swap_to_fallback as _swap_to_fallback,
)

TAG = __name__
SMS_CODE_ERROR = 10075
VOICE_SMS_COOLDOWN = 10205
VOICE_SMS_COOLDOWN_SECONDS = 60
VOICE_SMS_EXPIRED = 10206
VOICE_SMS_ATTEMPTS_EXHAUSTED = 10207
PLAYBACK_STOP_TIMEOUT_SECONDS = 2
# 报号中间常有停顿。这段静音内不播报，避免把用户后面的数字打断。
PHONE_PAUSE_SECONDS = 3
# 提交验证码后最多等多久（秒）。超时按失败处理，播报后接着开下一项。
# 用户说完验证码就听不到任何反馈，不能让他干等两分钟。
AUTH_CODE_WAIT_SECONDS = 15
# 没有验证码环节时（纯服务端自动化登录）可以等更久。
AUTH_POLL_WAIT_SECONDS = 90
# Tesla 网页 OAuth 需要用户在手机完成登录，等更久。
AUTH_OAUTH_WAIT_SECONDS = 300
# 轮询间隔（秒）。等结果期间一直按这个间隔查状态接口。
AUTH_POLL_INTERVAL_SECONDS = 1.5


# 仅关闭语音配置中的滴滴授权，保留后台绑定记录和日常工具调用。
def _disabled_auth_services():
    # 以点名入口列表为准，恢复入口后同步解除旧任务过滤。
    enabled = {service for service, _ in VoiceActivationSession.DIRECT_AUTH}
    return {
        service: label
        for service, label in {"didi": "滴滴出行"}.items()
        if service not in enabled
    }


_CN_COUNT = ["零", "一", "两", "三", "四", "五", "六", "七", "八", "九", "十"]

CN_DIGITS = {
    "零": "0",
    "〇": "0",
    "一": "1",
    "幺": "1",
    "壹": "1",
    "二": "2",
    "两": "2",
    "贰": "2",
    "三": "3",
    "叁": "3",
    "四": "4",
    "肆": "4",
    "五": "5",
    "伍": "5",
    "六": "6",
    "陆": "6",
    "七": "7",
    "柒": "7",
    "八": "8",
    "捌": "8",
    "九": "9",
    "玖": "9",
}

class _RepeatRequest:
    """模型判断：用户没听清，要设备把刚才的问题再说一遍。"""


REPEAT = _RepeatRequest()


class _SkipRequest:
    """模型判断：用户明确不想设置昵称，想跳过或用默认。"""


SKIP = _SkipRequest()
SUGGEST_NAME = object()


def compact_text(text):
    if not text:
        return ""
    return re.sub(r"[\s，。,.!！?？、]", "", str(text))


def digits_from_text(text):
    converted = []
    for char in str(text or ""):
        if char in CN_DIGITS:
            converted.append(CN_DIGITS[char])
        elif char.isdigit():
            converted.append(char)
    return "".join(converted)


def is_mobile_phone(digits):
    return bool(re.fullmatch(r"1\d{10}", digits or ""))


_SPOKEN_NUMBER_GROUP = re.compile(
    rf"[{''.join(CN_DIGITS)}0-9]+(?:[ ，,、-]+[{''.join(CN_DIGITS)}0-9]+)*"
)


def phone_candidates(text):
    # Match separate spoken groups, keeping unrelated digits out of the candidate.
    raw = unwrap_user_text(text)
    groups = _SPOKEN_NUMBER_GROUP.findall(raw)
    return [digits_from_text(group) for group in groups]


def mask_spoken_numbers(text):
    return _SPOKEN_NUMBER_GROUP.sub(
        lambda match: "[数字]" if len(digits_from_text(match[0])) >= 2 else match[0], text
    )


def numbered_slots(text):
    groups = []

    def replace(match):
        groups.append(digits_from_text(match[0]))
        return f"〔数字组{len(groups)}〕"

    return _SPOKEN_NUMBER_GROUP.sub(replace, unwrap_user_text(text)), groups


def selected_digits(data, groups):
    slot = (data or {}).get("slot")
    return groups[slot - 1] if type(slot) is int and 1 <= slot <= len(groups) else ""


def spoken_count(number):
    if 0 <= number < len(_CN_COUNT):
        return _CN_COUNT[number]
    return str(number)


def extract_code(text):
    groups = phone_candidates(text)
    return groups[0] if len(groups) == 1 and 4 <= len(groups[0]) <= 8 else None


def spoken_digits_only(text):
    """判断输入是否由逐位念出的数字组成。"""
    compact = compact_text(unwrap_user_text(text))
    if not compact:
        return False
    return all(char.isdigit() or char in CN_DIGITS for char in compact)


def isolated_code(text):
    """整句就是一串验证码。夹了别的意思时返回 None。"""
    code = extract_code(text)
    if not code or not spoken_digits_only(text):
        return None
    return code


_SUPPLEMENT_ACTIONS = ("content", "end", "repeat", "unclear")
_SUPPLEMENT_CONFIRM_INTENTS = ("accept", "more", "restart", "repeat", "unclear")
_CONFIRM_INTENTS = {"accept", "decline", "repeat", "correct", "unclear"}
# 绑定完成后的日常对话不再问模型。特斯拉即使暂时不能开通也要能认出来。
_AUTH_SERVICE_ALIASES = (
    ("luckin", ("瑞幸咖啡", "瑞幸")),
    ("didi", ("滴滴出行", "滴滴")),
    ("tesla", ("特斯拉",)),
)
_REBIND_COMMAND = re.compile(r"重新绑定|重新开通|再绑一次|再绑定一次|重绑")
_NICKNAME_REBIND_COMMAND = re.compile(
    r"(?:重新绑定|更换|换|改|重新设置|重新起)(?:一下|下|个)?(?:助手)?昵称"
    r"|改(?:一下|下|个)?名字|重新起名"
)
_PERSONA_REBIND_COMMAND = re.compile(
    r"(?:重新绑定|更换|换|改|重新选|重新设置)(?:一下|下|个)?(?:角色)?性格"
    r"|(?:换|改|更换)(?:一下|下|个)?角色"
)
# 只重做补充设定，不换性格模板。放在换性格之前匹配，避免「补充性格」被当成换性格。
_SUPPLEMENT_REBIND_COMMAND = re.compile(
    r"(?:重新绑定|重新设置|更换|改)?(?:一下|下|个)?(?:角色)?性格补充"
    r"|(?:重新)?补充(?:一下|下|个)?(?:角色)?性格"
    r"|重新补充|改补充|更换补充"
)
_UNBIND_COMMAND = re.compile(r"解除绑定|解绑")
_BIND_COMMAND = re.compile(r"绑定(?:一下|下|个)?技能|技能绑定")
_NAMED_BIND_COMMAND = re.compile(r"绑定")
_SKILL_NEGATION = re.compile(
    r"(?:不要|别|先别|不用|不想|先不|暂不|取消|能不|可不|并不|没有|勿)"
    r"(?:重新|再)?"
    r"(?:解除绑定|解绑|绑定|开通"
    r"|换(?:一下|下|个)?(?:助手)?昵称|改(?:一下|下|个)?(?:助手)?昵称|更换(?:助手)?昵称"
    r"|换(?:一下|下|个)?(?:角色)?性格|改(?:一下|下|个)?(?:角色)?性格|更换(?:角色)?性格"
    r"|换(?:一下|下|个)?角色|改(?:一下|下|个)?角色"
    r"|补充(?:一下|下|个)?(?:角色)?性格|性格补充|重新补充|改补充|更换补充)"
)
# 正式上线前改为 True，并在 _verify_unbind_sms 里接上验证码对话。
# 当前关闭：用户复述对 4 位验证码后直接删除设备和智能体。
UNBIND_SMS_VERIFY_ENABLED = False
_UNBIND_CONFIRM_NO = re.compile(r"不要|别解绑|不用|不想|取消|算了|先不|不确认|不解绑|先别")
_UNBIND_CONFIRM_REPEAT = re.compile(r"没听清|再说一遍|刚才说什么|你再说")
_SKILL_QUESTION_MARKERS = (
    "什么意思",
    "是什么",
    "为什么",
    "为何",
    "怎么",
    "如何",
    "是不是",
    "能不能",
    "吗",
)
_SHORT_NAME_LIMIT = 12
_SUPPLEMENT_LIMIT = 80
# 跳过称呼设置时的兜底。owner_title 不单独提交，而是与性格模板一起在 /role
# 一次性提交，后端 normalizeOwnerTitle 拒绝空值，所以跳过也必须给出称呼；
# 「主人」是该类设备的通用默认称呼。
_OWNER_DEFAULT = "主人"


def _valid_short_name(name, limit=_SHORT_NAME_LIMIT):
    return 1 <= len(name) <= limit


def _plain_name(compact):
    return compact.strip("「」")


def _log_guide(conn, level, message):
    logger = getattr(conn, "logger", None)
    if logger is None:
        return
    getattr(logger.bind(tag=TAG), level)(message)


def _intent_of(data, allowed):
    if not data:
        return None
    intent = str(data.get("intent") or "").strip()
    if intent not in allowed:
        return None
    return intent


def _flag_true(value):
    return value is True or str(value).lower() == "true"


async def _explicit_skill_refusal(conn, text, labels):
    """再确认一次：是不是明确放弃当前列出的技能。点名别的、闲聊、没选好都不是。"""
    offered = "、".join(labels) or _prompt("auth.choose.refusal_context")
    prompt = _prompt("auth.choose.explicit_refusal", skills=offered)
    data = await _ask_turn_json(conn, prompt, unwrap_user_text(text), "是否放弃授权")
    return bool(data) and _flag_true(data.get("refuse"))


async def confirm_turn(conn, text, subject):
    """同意、拒绝、改口，或让设备把问题再说一遍。模型失败时不当成同意。"""
    raw = unwrap_user_text(text).strip()
    if not compact_text(raw):
        return "unclear", ""
    asked = _prompt("common.confirm_user_message", subject=subject, text=raw)
    data = await _ask_turn_json(conn, _prompt("common.confirm"), asked, "确认意图")
    intent = _intent_of(data, _CONFIRM_INTENTS) or "unclear"
    value = _plain_name(compact_text((data or {}).get("value") or ""))
    if not _valid_short_name(value):
        value = ""
    if intent == "correct" and not value:
        intent = "unclear"
    _log_guide(conn, "info", f"确认意图: {raw} -> {intent} {value}")
    return intent, value


async def confirm_intent(conn, text, subject):
    intent, _ = await confirm_turn(conn, text, subject)
    return intent


async def resolve_skills_request(conn, text):
    """首次绑定仍问模型。问不出来就不绑定。"""
    raw = unwrap_user_text(text).strip()
    if not compact_text(raw):
        return None
    keyword = match_skill_command(conn, raw)
    if keyword and keyword[0] == "blocked":
        return keyword
    data = await _ask_llm_json(conn, _skill_request_prompt(), raw, "技能指令")
    intent = _intent_of(data, {"bind", "rebind", "none"})
    requested = _requested_auth_services(data)
    services = _named_auth_services(data)
    _log_guide(conn, "info", f"技能指令: {raw} -> {intent or ''} {services}")
    if intent in ("bind", "rebind"):
        mentioned = _mentioned_auth_services(compact_text(raw))
        if mentioned and all(s in _disabled_auth_services() for s in mentioned):
            return "blocked", mentioned
        if requested and not services:
            return "blocked", [s for s in requested if s in _disabled_auth_services()]
        return intent, services
    return None


def match_skill_command(conn, text):
    """绑定完成后的日常对话只认关键字，避免每句话都做一次意图判断。"""
    raw = unwrap_user_text(text).strip()
    compact = compact_text(raw)
    if not compact:
        return None
    requested = _mentioned_auth_services(compact)
    intent = _skill_command_intent(compact, requested)
    if intent is None:
        return None
    if _skill_command_rejected(compact):
        _log_guide(conn, "info", f"技能指令: {raw} -> 关键字忽略")
        return None
    if intent == "unbind":
        _log_guide(conn, "info", f"技能指令: {raw} -> unbind")
        return "unbind", []
    services = _named_auth_services({"services": requested})
    _log_guide(conn, "info", f"技能指令: {raw} -> {intent} {services}")
    if requested and not services:
        return "blocked", [s for s in requested if s in _disabled_auth_services()]
    return intent, services


def _skill_request_prompt():
    pairs = VoiceActivationSession.DIRECT_AUTH
    allowed = "、".join(service for service, _ in pairs)
    mapping = "，".join(
        _prompt("skills.request_mapping", skill=label, service=service)
        for service, label in pairs
    )
    blocked = "".join(
        _prompt("skills.request_disabled", skill=label)
        for label in _disabled_auth_services().values()
    )
    if not any(service == "tesla" for service, _ in pairs):
        blocked += _prompt("skills.request_tesla_disabled")
    return (
        _prompt("skills.request")
        + _prompt("skills.request_available", allowed=allowed, mapping=mapping)
        + blocked
    )


def _mentioned_auth_services(compact):
    hits = []
    for service, labels in _AUTH_SERVICE_ALIASES:
        for label in labels:
            index = compact.find(label)
            if index >= 0:
                hits.append((index, service))
                break
    services = []
    for _, service in sorted(hits):
        if service not in services:
            services.append(service)
    return services


def mentions_unbind(text):
    """这句话在说解绑。否定和疑问也算，用来避开意图识别。"""
    compact = compact_text(unwrap_user_text(text))
    return bool(compact) and _UNBIND_COMMAND.search(compact) is not None


def _keyword_unbind(conn, text):
    """这句话是不是明确要解绑。否定和疑问返回 False。"""
    command = match_skill_command(conn, text)
    return bool(command) and command[0] == "unbind"


def _new_unbind_code():
    return f"{secrets.randbelow(10000):04d}"


def _unbind_challenge_prompt(code, incorrect=False):
    spoken = spoken_digits(code)
    if incorrect:
        return _speech("unbind.invalid_code", code=spoken)
    return _speech("unbind.confirm", code=spoken)


def _unbind_repeated_code(text):
    """整句就是 4 位验证码时返回数字。夹了别的话不算复述。"""
    code = isolated_code(text)
    if code and len(code) == 4:
        return code
    return None


def _unbind_confirm_decision(text):
    """取消就停，没听清就再念一遍当前验证码。对错由复述的 4 位数字决定。"""
    compact = compact_text(unwrap_user_text(text))
    if not compact:
        return "unclear"
    if _UNBIND_CONFIRM_NO.search(compact):
        return "decline"
    if _UNBIND_CONFIRM_REPEAT.search(compact):
        return "repeat"
    return "unclear"


def _skill_command_intent(compact, services):
    if _UNBIND_COMMAND.search(compact):
        return "unbind"
    # 点名了技能或说了「技能」时，优先走技能绑定/重绑，不被换昵称、换性格抢走。
    skill_focus = bool(services) or ("技能" in compact)
    # 换昵称 / 性格补充 / 换性格要先于泛化的「重新绑定」，否则光说「重新绑定」会被当成重绑技能。
    if not skill_focus:
        if _NICKNAME_REBIND_COMMAND.search(compact):
            return "rebind_nickname"
        if _SUPPLEMENT_REBIND_COMMAND.search(compact):
            return "rebind_supplement"
        if _PERSONA_REBIND_COMMAND.search(compact):
            return "rebind_persona"
    if _REBIND_COMMAND.search(compact):
        return "rebind"
    if _BIND_COMMAND.search(compact):
        return "bind"
    if services and _NAMED_BIND_COMMAND.search(compact):
        return "bind"
    return None


def _skill_command_rejected(compact):
    if _SKILL_NEGATION.search(compact):
        return True
    return any(marker in compact for marker in _SKILL_QUESTION_MARKERS)


def _requested_auth_services(data):
    raw_services = (data or {}).get("services")
    if not isinstance(raw_services, list):
        return []
    services = []
    for service in raw_services:
        if isinstance(service, str) and service not in services:
            services.append(service)
    return services


def _named_auth_services(data):
    raw_services = (data or {}).get("services")
    if not isinstance(raw_services, list):
        return []
    allowed = {service for service, _ in VoiceActivationSession.DIRECT_AUTH}
    services = []
    for service in raw_services:
        if isinstance(service, str) and service in allowed and service not in services:
            services.append(service)
    return services


def _direct_rebind_announce(pairs):
    labels = "、".join(label for _, label in pairs)
    return _speech("skills.rebind_named", skills=labels)


async def resolve_skill_retry(conn, text, operation=None):
    """重试、稍后再说，或让设备把问题再说一遍。"""
    raw = unwrap_user_text(text).strip()
    if not compact_text(raw):
        return "unclear", False
    prompt = _prompt("skills.retry")
    if operation:
        prompt += _prompt("skills.retry_operation", operation=operation)
    data = await _ask_turn_json(conn, prompt, raw, "重试意图")
    intent = _intent_of(data, {"retry", "skip", "repeat", "unclear"}) or "unclear"
    rebind = bool(data) and _flag_true(data.get("rebind"))
    if rebind and intent == "unclear":
        intent = "retry"
    _log_guide(conn, "info", f"重试意图: {raw} -> {intent} rebind={rebind}")
    return intent, rebind


async def resolve_sms_reply(conn, text, retry=None):
    prompt = _prompt("sms.intent")
    intents = {"restart"}
    if retry:
        prompt += _prompt("sms.intent_retry_step", operation=retry)
        intents.add("accept")
    return await resolve_code_turn(conn, text, prompt, intents)


async def resolve_auth_reply(conn, text):
    return await resolve_code_turn(conn, text, _prompt("auth.sms.code_intent"), {"skip", "skip_all", "rebind"})


async def resolve_oauth_reply(conn, text):
    raw = unwrap_user_text(text).strip()
    if not compact_text(raw):
        return "unclear"
    data = await _ask_turn_json(conn, _prompt("auth.web.oauth_intent"), raw, "网页授权意图")
    intent = _intent_of(data, {"skip", "skip_all", "rebind", "repeat", "unclear"})
    _log_guide(conn, "info", f"网页授权意图: {raw} -> {intent or 'unclear'}")
    return intent or "unclear"


async def resolve_code_turn(conn, text, prompt, extra_intents):
    masked, groups = numbered_slots(text)
    prompt += _prompt("sms.number_slots")
    data = await _ask_turn_json(conn, prompt, masked, "验证码意图")
    intent = _intent_of(data, {"code", "resend", "repeat", "unclear"} | extra_intents)
    if intent != "code":
        return intent or "unclear", None
    code = selected_digits(data, groups)
    return "code", code if 4 <= len(code) <= 8 else None


async def resolve_phone_turn(conn, text, stage):
    prompt = _prompt("phone.intent", stage=stage)
    data = await _ask_turn_json(conn, prompt, unwrap_user_text(text), "手机号意图")
    intent = _intent_of(data, {"phone", "last_digit", "restart", "repeat", "accept",
                              "decline", "unclear"})
    if intent in {"phone", "last_digit"}:
        phone = data.get("phone")
        pattern = r"[0-9]" if intent == "last_digit" else r"[0-9]+"
        if isinstance(phone, str) and re.fullmatch(pattern, phone):
            return intent, phone
        return "unclear", ""
    return intent, ""


def parse_json_object(text):
    raw = (text or "").strip()
    if raw.startswith("```"):
        raw = re.sub(r"^```(?:json)?", "", raw).strip()
        raw = re.sub(r"```$", "", raw).strip()
    try:
        data = json.loads(raw)
    except Exception:
        match = re.search(r"\{.*\}", raw, re.S)
        if not match:
            return None
        try:
            data = json.loads(match.group(0))
        except Exception:
            return None
    if not isinstance(data, dict):
        return None
    return data


def parse_nickname_reply(text):
    data = parse_json_object(text)
    if not data:
        return None
    name = _plain_name(compact_text(data.get("nickname") or ""))
    if not _valid_short_name(name):
        return None
    return name


class OnboardingTurnControl(Exception):
    def __init__(self, intent):
        self.intent = intent


async def _ask_turn_json(conn, prompt, text, label):
    prompt += _prompt("common.turn_control")
    data = await _ask_llm_json(conn, prompt, text, label)
    control = _intent_of(data, {"wait", "help", "background"})
    if control:
        raise OnboardingTurnControl(control)
    return data


async def _ask_llm_json(conn, system_prompt, user_text, label):
    timeout = _failover_timeout(conn, "LLM")
    while True:
        llm = getattr(conn, "llm", None)
        if llm is None or not hasattr(llm, "response_no_stream"):
            # 语音激活可能还没有对话模型（初始化失败，或选中的那个根本建不起来）。
            # 这里直接返回的话，管理员随后配上的新模型永远不会被拉进来。
            _log_guide(conn, "warning", f"{label}时没有可用的对话模型，尝试加载备用provider")
            if not await _swap_to_fallback(conn, "LLM"):
                return None
            llm = getattr(conn, "llm", None)
            if llm is None or not hasattr(llm, "response_no_stream"):
                return None
            continue
        try:
            reply = await asyncio.wait_for(
                asyncio.to_thread(llm.response_no_stream, system_prompt, user_text),
                timeout=timeout,
            )
            return parse_json_object(reply)
        except Exception as exc:
            _log_guide(conn, "warning", f"{label}服务失败({exc})，尝试切换备用provider")
            _mark_current_failed(conn, "LLM")
            if not await _swap_to_fallback(conn, "LLM"):
                return None


async def extract_nickname(conn, text):
    """每句都问模型。返回昵称、REPEAT、SKIP，或 None。"""
    raw = unwrap_user_text(text).strip()
    if not compact_text(raw):
        return None
    prompt = _prompt("nickname.extract")
    data = await _ask_turn_json(conn, prompt, raw, "提取昵称")
    intent = _intent_of(data, {"answer", "repeat", "unclear", "skip", "suggest"})
    if intent == "suggest":
        return SUGGEST_NAME
    if intent == "repeat":
        return REPEAT
    if intent == "skip":
        _log_guide(conn, "info", f"昵称识别: {raw} -> 跳过")
        return SKIP
    if intent != "answer":
        return None
    nickname = parse_nickname_reply(json.dumps(data, ensure_ascii=False) if data else "")
    _log_guide(conn, "info", f"昵称识别: {raw} -> {nickname or ''}")
    return nickname


def parse_owner_reply(text):
    data = parse_json_object(text)
    if not data:
        return None
    title = _plain_name(compact_text(data.get("title") or ""))
    if not _valid_short_name(title):
        return None
    return title


async def extract_owner_title(conn, text, skippable=False):
    """每句都问模型。返回称呼、REPEAT、SKIP，或 None。"""
    raw = unwrap_user_text(text).strip()
    if not compact_text(raw):
        return None
    prompt = _prompt("greeting.extract_title")
    if skippable:
        prompt += "\n" + _prompt("greeting.allow_skip")
    data = await _ask_turn_json(conn, prompt, raw, "提取称呼")
    intent = _intent_of(data, {"answer", "repeat", "unclear", "skip"})
    if intent == "repeat":
        return REPEAT
    if intent == "skip":
        _log_guide(conn, "info", f"称呼识别: {raw} -> 跳过")
        return SKIP
    if intent != "answer":
        return None
    title = parse_owner_reply(json.dumps(data, ensure_ascii=False) if data else "")
    _log_guide(conn, "info", f"称呼识别: {raw} -> {title or ''}")
    return title


def clean_supplement(text):
    raw = unwrap_user_text(text).strip()
    return raw.strip("，。,.!！?？、 \n\t")


# 没点名其他角色时，这些说法就是保持列表第一项（当前正在用的性格）。
_KEEP_CURRENT_PERSONA_PHRASES = (
    "不用换了",
    "不用换",
    "不要换了",
    "不要换",
    "不换了",
    "不换",
    "就这个吧",
    "就这个",
    "就这样吧",
    "就这样",
    "就当前这个",
    "就当前",
    "就现在这个",
    "就现在的",
    "就现在",
    "当前这个",
    "现在这个",
    "保持现在的",
    "保持现在",
    "保持当前",
    "保持这个",
    "随便吧",
    "随便",
)
_OTHER_PERSONA_ORDINAL = re.compile(r"第(?:[2-9]|[1-9][0-9]|[二三四五六七八九]|十)个")
_KEEP_CURRENT_FILLER = re.compile(r"[的吧啊呀了呢嘛好我还是]")


def keeps_current_persona_phrase(text, names):
    """整句只是在说保持当前性格，没有改选别的。"""
    compact = compact_text(unwrap_user_text(text))
    if not compact or not names:
        return False
    if _OTHER_PERSONA_ORDINAL.search(compact):
        return False
    others = [compact_text(name) for name in names[1:] if compact_text(name)]
    if any(name and name in compact for name in others):
        return False
    rest = compact.replace(compact_text(names[0]), "")
    rest = re.sub(r"第[1一]个", "", rest)
    matched = False
    for phrase in _KEEP_CURRENT_PERSONA_PHRASES:
        if phrase in rest:
            rest = rest.replace(phrase, "")
            matched = True
    if not matched:
        return False
    rest = _KEEP_CURRENT_FILLER.sub("", rest)
    return not rest


async def resolve_persona(conn, text, names, candidate=None):
    """Interpret the full utterance and validate any selection against the catalog."""
    raw = unwrap_user_text(text).strip()
    if not names or not compact_text(raw):
        return None
    # 还没进入某一项的确认时，保持当前这一项不靠模型。
    if candidate is None and keeps_current_persona_phrase(raw, names):
        _log_guide(conn, "info", f"选择性格: {raw} -> 保持{names[0]}")
        return names[0]
    options = "、".join(f"{index}. {name}" for index, name in enumerate(names, 1))
    prompt = _prompt("persona.selection_context", options=options, current=names[0])
    if candidate:
        prompt += _prompt("persona.pending_candidate", candidate=candidate)
    prompt += _prompt("persona.selection_rules")
    data = await _ask_turn_json(conn, prompt, raw, "选择性格")
    intent = _intent_of(data, {"answer", "repeat", "wait", "accept", "decline", "unclear"})
    if intent == "repeat":
        return REPEAT
    if intent in {"accept", "decline"}:
        return intent, None
    if intent != "answer":
        return None
    ordinal = data.get("ordinal")
    if ordinal is not None:
        if type(ordinal) is not int:
            return None
        if not 1 <= ordinal <= len(names):
            return "out_of_range", None
        return names[ordinal - 1]
    chosen = str(data.get("template") or "").strip()
    return next((name for name in names if compact_text(name) == compact_text(chosen)), None)


async def resolve_supplement_turn(conn, text, collected=""):
    """判断这一句是继续补充、示意结束、要求重听，还是听不清。

    返回 (action, content)。action 为 content 时 content 是这一句的要求。
    """
    raw = unwrap_user_text(text).strip()
    if not compact_text(raw):
        return "unclear", ""
    asked = _prompt(
        "supplement.collect_user_message", collected=collected or "暂无", text=raw
    )
    prompt = _prompt("supplement.collect")
    data = await _ask_turn_json(conn, prompt, asked, "判断补充")
    action = str((data or {}).get("action") or "").strip()
    if action not in (*_SUPPLEMENT_ACTIONS, "edit", "continue"):
        return "unclear", ""
    content = ""
    if action == "content":
        content = clean_supplement((data or {}).get("text") or "") or clean_supplement(raw)
    if action == "edit":
        content = clean_supplement((data or {}).get("text") or "")
    _log_guide(conn, "info", f"补充识别: {raw} -> {action} {content}")
    return action, content


async def resolve_supplement_confirm(conn, text, collected):
    """复述完补充后等确认。同意、还要补充、重说、重听，或听不清。"""
    raw = unwrap_user_text(text).strip()
    if not compact_text(raw):
        return "unclear", ""
    asked = _prompt("supplement.confirm_user_message", collected=collected, text=raw)
    prompt = _prompt("supplement.confirm")
    data = await _ask_turn_json(conn, prompt, asked, "确认补充")
    intent = str((data or {}).get("intent") or "").strip()
    if intent not in _SUPPLEMENT_CONFIRM_INTENTS:
        return "unclear", ""
    content = clean_supplement((data or {}).get("text") or "")
    _log_guide(conn, "info", f"确认补充: {raw} -> {intent} {content}")
    return intent, content


def parse_persona_catalog(payload):
    """模板接口返回名称列表，或带音色编码的对象列表。"""
    names = []
    voices = {}
    for item in payload or []:
        if isinstance(item, str) and item.strip():
            names.append(item.strip())
            continue
        if not isinstance(item, dict) or not item.get("name"):
            continue
        name = str(item["name"]).strip()
        if not name:
            continue
        names.append(name)
        voice = str(item.get("voice") or "").strip()
        if voice:
            voices[name] = voice
    return names, voices


def apply_persona_voice(tts, voice):
    """下一句合成改用这个音色。火山会话按句启动，改 voice 即可。"""
    if not voice or tts is None or not hasattr(tts, "voice"):
        return False
    tts.voice = voice
    return True


def sync_refreshed_tts_voice(config, tts, private):
    """刷新私有配置后，把新的音色同步回内存配置和当前匹配的 TTS 实例。"""
    if not isinstance(private, dict):
        return False
    tts_blocks = private.get("TTS")
    if not isinstance(tts_blocks, dict):
        return False
    selected = (private.get("selected_module") or {}).get("TTS")
    if not selected and isinstance(config, dict):
        selected = (config.get("selected_module") or {}).get("TTS")
    if not selected or not isinstance(tts_blocks.get(selected), dict):
        return False
    voice = str(tts_blocks[selected].get("private_voice") or "").strip()
    if not voice:
        return False
    if isinstance(config, dict):
        config.setdefault("TTS", {})
        if isinstance(config["TTS"].get(selected), dict):
            config["TTS"][selected]["private_voice"] = voice
        else:
            config["TTS"][selected] = dict(tts_blocks[selected])
    current_selected = (
        (config.get("selected_module") or {}).get("TTS")
        if isinstance(config, dict)
        else None
    )
    if current_selected == selected:
        apply_persona_voice(tts, voice)
    return True


def spoken_ordinal(number):
    """序号用「二」，不用「两」。"""
    if number == 2:
        return "二"
    return spoken_count(number)


def persona_menu(names):
    """第一个模板是当前默认性格，用户说「不用换」等于选它。"""
    parts = []
    for index, name in enumerate(names, 1):
        label = _speech("persona.menu_item", ordinal=spoken_ordinal(index), name=name)
        if index == 1:
            label += _speech("persona.menu_current")
        parts.append(label)
    return _speech("persona.menu_start") + "。".join(parts) + _speech("persona.menu_end")


def spoken_digits(number):
    return "，".join(list(number))


async def _verify_unbind_sms(session):
    """解绑前的短信验证码口子。关闭时直接放行。

    正式上线前把 UNBIND_SMS_VERIFY_ENABLED 设为 True，并在这里接上：
    播报当前绑定手机号、发送验证码、校验通过后返回 True。
    用户放弃、验证失败，或这段对话还没接上时返回 False，不能删除绑定。
    """
    if not UNBIND_SMS_VERIFY_ENABLED:
        return True
    await session._say(_speech("unbind.sms_unavailable"))
    return False


async def decline_unbind(conn):
    """说了解绑，但是否定或在提问。不执行，也不再做意图识别。"""
    handler = getattr(conn, "voice_activation_handler", None)
    if handler is not None and hasattr(handler, "_say"):
        await handler._say(_speech("unbind.cancelled"))
        return
    await VoiceActivationSession(conn, stage="skills")._say(_speech("unbind.cancelled"))


async def dispatch_skill_keyword(conn, command):
    """绑定完成后的口令已经匹配好了。命中就进入对应流程并返回 True。"""
    if not command:
        return False
    intent, services = command
    if intent == "unbind":
        await start_unbind(conn)
        return True
    if intent == "blocked":
        await say_blocked_skill(conn, services)
        return True
    if intent == "rebind_nickname":
        await start_nickname_rebind(conn)
        return True
    if intent == "rebind_supplement":
        await start_supplement_rebind(conn)
        return True
    if intent == "rebind_persona":
        await start_persona_rebind(conn)
        return True
    if intent in ("bind", "rebind"):
        await start_skills_onboarding(
            conn,
            announce=_speech("skills.rebind" if intent == "rebind" else "skills.start"),
            rebind=intent == "rebind",
            services=services,
        )
        return True
    return False


async def _reject_busy_profile_rebind(conn):
    handler = getattr(conn, "voice_activation_handler", None)
    if handler is None:
        return False
    if hasattr(handler, "_say"):
        await handler._say(_speech("common.busy"))
    return True


async def start_nickname_rebind(conn):
    """日常对话里说「换昵称」：只改助手名字，不重走角色和技能引导。"""
    if await _reject_busy_profile_rebind(conn):
        return
    session = VoiceActivationSession(conn, stage="nickname", profile_rebind=True)
    conn.voice_activation_handler = session
    await session._say(_speech("nickname.rebind"))
    await session.start()


async def start_persona_rebind(conn):
    """日常对话里说「换性格」：只改角色模板和补充，不重走技能引导。"""
    if await _reject_busy_profile_rebind(conn):
        return
    session = VoiceActivationSession(conn, stage="role", profile_rebind=True)
    conn.voice_activation_handler = session
    await session._say(_speech("persona.rebind"))
    await session.start()


async def start_supplement_rebind(conn):
    """日常对话里说「补充性格」：保留当前性格模板，只重做补充设定。"""
    if await _reject_busy_profile_rebind(conn):
        return
    session = VoiceActivationSession(
        conn, stage="role", profile_rebind=True, supplement_only=True
    )
    conn.voice_activation_handler = session
    session._start_idle_watch()
    await session._say(_speech("supplement.rebind"))
    await session._ask_supplement()


async def start_unbind(conn):
    """用户说「解绑」后播报 4 位验证码，复述正确才删除。昵称和角色设定进行中不从这里进入。"""
    handler = getattr(conn, "voice_activation_handler", None)
    if isinstance(handler, VoiceActivationSession) and getattr(handler, "stage", None) == "skills":
        await handler.ask_unbind_confirm()
        return
    if handler is not None and hasattr(handler, "_say"):
        await handler._say(_speech("common.busy"))
        return
    session = VoiceActivationSession(conn, stage="skills")
    session._unbind_standalone = True
    conn.voice_activation_handler = session
    await session.ask_unbind_confirm()


def _blocked_skill_prompt(services=None):
    labels = [_disabled_auth_services()[s] for s in services or [] if s in _disabled_auth_services()]
    return _speech("skills.unavailable", skills="、".join(labels or ["特斯拉"]))


async def say_blocked_skill(conn, services=None):
    """点名了当前关闭的技能，不进入授权。"""
    prompt = _blocked_skill_prompt(services)
    handler = getattr(conn, "voice_activation_handler", None)
    if handler is not None and hasattr(handler, "_say"):
        await handler._say(prompt)
        return
    await VoiceActivationSession(conn, stage="skills")._say(prompt)


async def start_skills_onboarding(conn, announce=None, rebind=False, services=None):
    """日常对话中主动说「绑定技能」时进入授权绑定。

    没点名时按队列依次开通，已开通的跳过。点名当前开放的技能时只重绑那几项。
    引导还没做完时，配完通用技能仍要重启；已经配过之后只重配授权技能，不因此重启。
    """
    requested = _requested_auth_services({"services": list(services or [])})
    named = VoiceActivationSession.named_auth_pairs(requested)
    if requested and not named:
        await say_blocked_skill(conn, requested)
        return
    if named:
        rebind = True
        announce = _direct_rebind_announce(named)
    first_general = getattr(conn, "voice_onboarding", None) in ("skills", "skills_quiet")
    if getattr(conn, "voice_activation_handler", None) is not None:
        handler = conn.voice_activation_handler
        if getattr(handler, "stage", None) == "skills":
            if first_general:
                handler._reboot_after_general = True
            handler.include_auth = True
            handler._named_services = [service for service, _ in named] or None
            handler.ask_auth_consent = not named
            if rebind:
                handler.rebind_auth = True
            handler._announce_skill_failure = True
            conn.speak_skill_failure = True
            conn.voice_onboarding = "skills"
            if announce:
                await handler._say(announce)
            if not handler._skill_bind_inflight:
                await handler._bind_skills()
            return
        await handler._say(_speech("common.busy"))
        return
    conn.voice_onboarding = "skills"
    conn.skills_pending = True
    conn.voice_activation_handler = VoiceActivationSession(
        conn, stage="skills", include_auth=True, rebind_auth=rebind, ask_auth_consent=not named
    )
    conn.voice_activation_handler._reboot_after_general = first_general
    conn.voice_activation_handler._named_services = [service for service, _ in named] or None
    if announce:
        await conn.voice_activation_handler._say(announce)
    await conn.voice_activation_handler.start()


def unwrap_user_text(text):
    raw = (text or "").strip()
    if raw.startswith("{") and raw.endswith("}"):
        try:
            import json

            data = json.loads(raw)
            if isinstance(data, dict) and data.get("content"):
                return str(data["content"])
        except Exception:
            return raw
    return raw


def speak(conn, text):
    # sentence_id 由 _say 先分配，并已先下发 tts start。这里不要再换编号。
    if not getattr(conn, "sentence_id", None):
        conn.sentence_id = uuid.uuid4().hex
    conn.tts.store_tts_text(conn.sentence_id, text)
    conn.tts.tts_text_queue.put(
        TTSMessageDTO(
            sentence_id=conn.sentence_id,
            sentence_type=SentenceType.FIRST,
            content_type=ContentType.ACTION,
        )
    )
    conn.tts.tts_one_sentence(conn, ContentType.TEXT, content_detail=text)
    conn.tts.tts_text_queue.put(
        TTSMessageDTO(
            sentence_id=conn.sentence_id,
            sentence_type=SentenceType.LAST,
            content_type=ContentType.ACTION,
        )
    )


_SKIP_STEP_WORDS = {"跳过", "跳过这一步", "跳过这步", "先跳过", "跳过当前步骤"}


class VoiceActivationSession:
    CUSTOM_STEP = "custom_step"
    OFFER_SKILLS = "offer_skills"
    GREET = "greet"
    CONFIRM_GREET = "confirm_greet"
    ASK_PHONE = "ask_phone"
    CONFIRM_PHONE = "confirm_phone"
    ASK_CODE = "ask_code"
    ASK_NICKNAME = "ask_nickname"
    CONFIRM_NICKNAME = "confirm_nickname"
    ASK_AUTH_CONSENT = "ask_auth_consent"
    ASK_PERSONA = "ask_persona"
    CONFIRM_PERSONA = "confirm_persona"
    ASK_SUPPLEMENT = "ask_supplement"
    CONFIRM_SUPPLEMENT = "confirm_supplement"
    RETRY_SKILLS = "retry_skills"
    ASK_AUTH_CODE = "ask_auth_code"
    ASK_AUTH_OAUTH = "ask_auth_oauth"
    # 配置完毕到重启下发之间的终态：不再接收用户输入，避免误触发上一步的提问。
    RETRY_SMS = "retry_sms"
    RETRY_AUTH_SUMMARY = "retry_auth_summary"
    RETRY_SKILLS_COMPLETE = "retry_skills_complete"
    CONFIRM_UNBIND = "confirm_unbind"
    REBOOTING = "rebooting"

    # 当前仅开放瑞幸，滴滴和特斯拉暂不提供语音开通入口。
    # 首次引导和用户主动说「绑定技能」都先征求授权同意，可选择、可跳过。
    # 点名某项时走 DIRECT_AUTH，不限于下面的依次开通队列。
    DIRECT_AUTH = (
        ("luckin", "瑞幸咖啡"),
        # ("didi", "滴滴出行"),  # 暂时屏蔽点名开通入口，恢复时取消注释并同步恢复授权提示。
        # ("tesla", "特斯拉"),  # 暂时屏蔽点名开通入口，恢复时取消注释。
    )
    AUTH_QUEUE = (
        ("luckin", "瑞幸咖啡"),
        # ("didi", "滴滴出行"),  # 暂时屏蔽依次开通入口，恢复时取消注释并同步恢复授权提示。
        # ("tesla", "特斯拉"),  # 暂时屏蔽依次开通入口，恢复时取消注释。
    )

    @classmethod
    def named_auth_pairs(cls, services):
        wanted = []
        for service in services or []:
            if isinstance(service, str) and service not in wanted:
                wanted.append(service)
        return [pair for pair in cls.DIRECT_AUTH if pair[0] in wanted]

    def __init__(
        self,
        conn,
        stage="bind",
        announce_bind_success=False,
        include_auth=False,
        rebind_auth=False,
        ask_auth_consent=False,
        profile_rebind=False,
        supplement_only=False,
    ):
        self.conn = conn
        self.stage = stage
        if stage == "bind":
            self.state = self.GREET
        elif stage == "nickname":
            self.state = self.ASK_NICKNAME
        elif stage == "role":
            self.state = self.ASK_PERSONA
        else:
            self.state = self.RETRY_SKILLS
        self.phone = None
        self.phone_digits = ""
        self.nickname = None
        # 模型连续判 unclear 的次数。用于切换引导话术，避免重复同一句提示。
        self._nickname_misses = 0
        config = getattr(conn, "config", None) or {}
        explicit_title = config.get("owner_title")
        if isinstance(explicit_title, str) and explicit_title.strip():
            resolved_title = explicit_title.strip()
        else:
            saved_title = re.search(r"\[主人称呼\]\s*请称呼用户为「([^」\n]{1,12})」。", config.get("prompt") or "")
            resolved_title = saved_title[1] if saved_title else None
        self.owner_title = resolved_title if resolved_title and stage != "bind" else None
        self._sms_retry_action = None
        self._last_sms_send = None
        self._retry_bind_code = None
        self.persona_name = None
        self.persona_templates = []
        self.persona_voices = {}
        # 补充设定可以分几句说，逐句记下来，最后一起提交。
        self.supplement_parts = []
        self.announce_bind_success = announce_bind_success
        self.auth_queue = []
        self.auth_service = None
        self.auth_label = None
        self.auth_task_id = None
        self.auth_done = []
        self.auth_succeeded = []
        self.auth_failed = []
        self.auth_skipped = []
        self._named_services = None
        self._reboot_after_complete = False
        # 第一次配完通用技能必须重启。之后只重配授权技能时保持关闭。
        self._reboot_after_general = False
        self._completion_prefix = None
        self._auth_status_after_code = None
        self._busy = False
        self._phone_epoch = 0
        self._phone_wait_task = None
        self._asr_ready_task = None
        self._idle_task = None
        self._giving_up = False
        self._skill_bind_inflight = False
        self._announce_skill_failure = False
        self._auth_polling = False
        self._oauth_poll_task = None
        # 只有第一次技能引导，或用户主动说「绑定技能」，才自动跑当前开放的授权技能。
        self.include_auth = include_auth
        self.ask_auth_consent = ask_auth_consent
        # 用户说「重新绑定」时，已开通的授权技能也再走一遍。
        self.rebind_auth = rebind_auth
        # 日常对话里临时换昵称、换性格或只改补充。完成后卸掉会话，不推进后续引导。
        self._profile_rebind = profile_rebind
        # 只重做补充设定时跳过性格模板选择，走 /role/supplement。
        self._supplement_only = supplement_only
        # 日常对话里临时拉起的解绑。取消或失败后卸掉，避免停在技能引导里。
        self._unbind_standalone = False
        self._state_before_unbind = None
        self._unbind_code = None
        self._skippable, self._configured_steps, self._offer_skills_skip = load_flow()
        self._entered_skills = False
        self._custom_before = None
        self._custom_results = {}

    async def start(self):
        if self.stage in ("bind", "nickname", "role"):
            self.conn.logger.bind(tag=TAG).info(
                f"语音激活二次确认: {'开启' if self._confirm_enabled() else '关闭'}"
            )
        self._start_idle_watch()
        drafts = getattr(getattr(self.conn, "server", None), "_voice_onboarding_drafts", {})
        draft = drafts.pop((self._mac(), self.stage), None)
        if draft and time.monotonic() - draft[0] < 1800:
            for field, value in draft[1].items():
                setattr(self, field, value)
            if self.state in {"ask_owner", "confirm_owner"}:
                self.state = self.ASK_PERSONA
            if self.persona_name:
                self._use_persona_voice(self.persona_name)
            if self.state in (self.ASK_AUTH_CODE, self.ASK_AUTH_OAUTH):
                await self._resume_auth(after_code=bool(self._auth_status_after_code))
            else:
                await self._repeat_prompt()
            return
        if self.stage == "skills":
            await self._bind_skills()
            return
        if self.state == self.ASK_NICKNAME:
            await self._begin_nickname()
            return
        if self.state == self.GREET:
            await self._begin_greeting()
            return
        if self.state == self.ASK_PERSONA:
            await self._begin_persona()
            return
        await self._begin_phone()

    async def _begin_greeting(self):
        if not await self._run_custom_before("greeting"):
            await self._prompt_and_listen(_speech("greeting.welcome"))

    async def _begin_nickname(self):
        if not await self._run_custom_before("nickname"):
            prefix = _speech("sms.finish.bind_success_prefix") if self.announce_bind_success else ""
            await self._say(prefix + _speech("nickname.ask"))

    async def _begin_phone(self):
        if not await self._run_custom_before("phone"):
            if self.owner_title:
                speech = _speech("phone.ask_with_title", title=self.owner_title)
            elif self.state in (self.GREET, self.CONFIRM_GREET):
                speech = _speech("phone.ask_after_greeting")
            else:
                speech = _speech("phone.ask")
            self.state = self.ASK_PHONE
            self.phone_digits = ""
            await self._prompt_and_listen(speech)

    def _current_configured_step(self):
        return next(
            (step for step in self._configured_steps
             if step.before == self._custom_before and step.id not in self._custom_results),
            None,
        )

    async def _run_custom_before(self, checkpoint):
        if self._profile_rebind or not any(
            step.before == checkpoint and step.id not in self._custom_results
            for step in self._configured_steps
        ):
            return False
        self._custom_before = checkpoint
        self.state = self.CUSTOM_STEP
        await self._repeat_prompt()
        return True

    async def _resume_after_custom(self):
        checkpoint = self._custom_before
        self._custom_before = None
        self.state, resume = {
            "greeting": (self.GREET, self._begin_greeting),
            "phone": (self.CONFIRM_GREET, self._begin_phone),
            "sms": (self.CONFIRM_PHONE, self._send_sms),
            "nickname": (self.ASK_NICKNAME, self._begin_nickname),
            "persona": (self.ASK_PERSONA, self._begin_persona),
            "supplement": (self.ASK_SUPPLEMENT, self._ask_supplement),
            "skills": (self.RETRY_SKILLS, self._bind_skills),
            "authorization": (self.RETRY_SKILLS, self._begin_authorization),
            "completion": (self.RETRY_SKILLS_COMPLETE, self._resume_skills_completion),
        }[checkpoint]
        await resume()

    async def _call_configured_api(self, api, arguments):
        from config.manage_api_client import ManageApiClient

        if ManageApiClient._get_instance() is None:
            raise RuntimeError("语音服务未连接管理后台")
        # 业务接口可能已经写入。单次调用由用户重新回答才会重试。
        async with ManageApiClient._build_client() as client:
            return await asyncio.wait_for(
                ManageApiClient._async_request(client, api.method, api.path, **arguments),
                timeout=15,
            )

    async def _on_custom_step(self, text):
        step = self._current_configured_step()
        if step is None:
            await self._resume_after_custom()
            return
        if compact_text(text) in _SKIP_STEP_WORDS:
            data = {"intent": "skip"}
        else:
            data = await _ask_turn_json(
                self.conn,
                _prompt(
                    "custom.answer",
                    instruction=step.instruction,
                    schema=json.dumps(step.answer_validator.schema, ensure_ascii=False),
                ),
                text,
                step.id,
            )
        intent = _intent_of(data, {"answer", "skip", "repeat", "unclear"})
        if intent == "skip" and step.skippable:
            result, message = {"skipped": True}, step.speech.get("skipped")
        elif intent == "answer" and "answer" in data and step.answer_validator.is_valid(data["answer"]):
            result, message = {"answer": data["answer"]}, step.speech.get("done")
            if step.api:
                try:
                    arguments = step.api.arguments({
                        "device_id": self._mac(),
                        "answer": data["answer"],
                        "steps": self._custom_results,
                    })
                    response = await self._call_configured_api(step.api, arguments)
                    step.api.response_validator.validate(response)
                    result["response"] = response
                except Exception as exc:
                    _log_guide(self.conn, "warning", f"自定义步骤 {step.id} 接口失败: {type(exc).__name__}")
                    await self._say(step.speech.get("api_failed") or _speech("custom.api_failed"))
                    return
        else:
            message = step.speech.get("retry") if intent != "repeat" else None
            if message:
                await self._say(message)
            else:
                await self._repeat_prompt()
            return
        self._custom_results[step.id] = result
        if message:
            await self._say(message)
            await self._wait_spoken()
        if self._current_configured_step():
            await self._repeat_prompt()
        else:
            await self._resume_after_custom()

    def _prune_disabled_auth(self):
        self.auth_queue = [pair for pair in self.auth_queue if pair[0] not in _disabled_auth_services()]
        for field in ("auth_done", "auth_succeeded", "auth_failed", "auth_skipped"):
            setattr(self, field, [label for label in getattr(self, field) if label not in _disabled_auth_services().values()])
        if self._named_services is not None:
            self._named_services = [service for service in self._named_services if service not in _disabled_auth_services()]

    async def _skip_disabled_auth(self):
        self._prune_disabled_auth()
        # 解绑确认优先，取消解绑后再按恢复的授权状态跳过关闭的服务。
        if self.state == self.CONFIRM_UNBIND:
            return False
        if self.auth_service not in _disabled_auth_services():
            return False
        # 旧任务只取消，不继续查结果、提交验证码或播报旧提示。
        await self._cancel_auth_task()
        self.auth_service = None
        self.auth_label = None
        self._auth_status_after_code = None
        await self._run_next_auth()
        return True

    async def _resume_auth(self, after_code=False):
        if await self._skip_disabled_auth():
            return
        if self.auth_task_id or self.auth_service == "tesla":
            try:
                payload = {"macAddress": self._mac()}
                if self.auth_task_id:
                    payload["taskId"] = self.auth_task_id
                if self.auth_service:
                    payload["service"] = self.auth_service
                result = await self._post(
                    "/device/voice-activation/skills/auth/status",
                    payload,
                )
            except Exception as exc:
                self.conn.logger.bind(tag=TAG).warning(f"恢复授权状态查询失败: {exc}")
                await self._wait_for_auth_status_retry(after_code)
                return
            status = (result or {}).get("status")
            error_code = (result or {}).get("errorCode")
            self._auth_status_after_code = None
            if status != "skipped" and error_code not in {"TASK_NOT_FOUND", "TASK_EXPIRED", "TASK_CANCELED"}:
                if status in {"waiting_code", "waiting_oauth", "pending", "done", "already_bound", "failed"}:
                    await self._handle_auth_result(result, after_code=after_code)
                else:
                    await self._wait_for_auth_status_retry(after_code)
                return
            self.auth_task_id = None
        if self.auth_service and self.auth_label:
            self.auth_queue.insert(0, (self.auth_service, self.auth_label))
        await self._run_next_auth()

    async def _wait_for_auth_status_retry(self, after_code):
        self.state = self.ASK_AUTH_OAUTH if self.auth_service == "tesla" else self.ASK_AUTH_CODE
        self._auth_status_after_code = after_code
        await self._repeat_prompt()

    def _allow_barge_in(self):
        # 首次语音配置按固定播报、完整收听、再回答的节奏推进。
        # 所有阶段都禁止用户语音打断，避免播报尾音、回声或重复报码让状态提前跳转。
        return False

    async def handle_text(self, text):
        if self._busy or self._giving_up:
            return
        # 已播报「即将重启」，等待下发重启工具期间不再处理任何输入。
        if self.state == self.REBOOTING:
            return
        # 首次语音配置播报期间不接收用户输入。等播报完整结束、设备重新进入聆听后再回答。
        if self._playback_active() or getattr(self.conn, "client_is_speaking", False):
            if not self._allow_barge_in():
                return
            from core.handle.abortHandle import handleAbortMessage

            await handleAbortMessage(self.conn)
        content = unwrap_user_text(text)
        if not content:
            return
        self._busy = True
        try:
            await self._send_recognized_text(content)
            if self.state == self.CONFIRM_UNBIND:
                await self._on_confirm_unbind(content)
                return
            # 技能引导进行中说「解绑」只认关键字，先问一次，不把这句话送去意图识别。
            if self.stage == "skills" and mentions_unbind(content):
                if _keyword_unbind(self.conn, content):
                    await self.ask_unbind_confirm()
                else:
                    await self._say(_speech("unbind.cancelled"))
                return
            if self.state != self.CUSTOM_STEP and await self._speak_if_user_requests_skills(content):
                return
            wakeup_words = self.conn.config.get("wakeup_words") or []
            if content in wakeup_words:
                await self._repeat_prompt()
                return
            await self._dispatch(content)
        except OnboardingTurnControl as control:
            if control.intent == "wait":
                await self._wait_for_user()
            elif control.intent == "help":
                await self._help_current_step()
        finally:
            self._busy = False

    async def _help_current_step(self):
        if await self._skip_disabled_auth():
            return
        if self._auth_status_after_code is not None or self._sms_retry_action in {"resend", "verify"}:
            await self._repeat_prompt()
        elif self.state == self.ASK_CODE:
            await self._say(_speech("sms.help"))
        elif self.state == self.ASK_AUTH_CODE:
            label = self.auth_label or "技能"
            await self._say(_speech("auth.sms.code_help", skill=label))
        elif self.state == self.ASK_AUTH_OAUTH:
            label = self.auth_label or "特斯拉"
            await self._say(_speech("auth.web.oauth_help", skill=label))
        else:
            await self._repeat_prompt()

    async def _wait_for_user(self):
        hint = _speech("common.wait")
        if self.state in (self.ASK_PHONE, self.CONFIRM_PHONE):
            hint = _speech("phone.wait")
        elif self.state in (self.ASK_PERSONA, self.CONFIRM_PERSONA):
            hint = _speech("persona.wait")
        elif self.state == self.ASK_AUTH_OAUTH:
            hint = _speech("auth.web.oauth_wait")
        elif self.state in (self.ASK_CODE, self.ASK_AUTH_CODE):
            hint = _speech("sms.wait")
        elif self.state in (self.ASK_SUPPLEMENT, self.CONFIRM_SUPPLEMENT):
            hint = _speech("supplement.wait")
        await self._say(hint)

    async def _dispatch(self, text):
        if self.state == self.CUSTOM_STEP:
            await self._on_custom_step(text)
            return
        if compact_text(text) in _SKIP_STEP_WORDS and await self._skip_current_step():
            return
        if self.state == self.OFFER_SKILLS:
            intent = await confirm_intent(self.conn, text, _speech("skills.offer"))
            if intent == "accept":
                self._entered_skills = True
                await self._bind_skills()
            elif intent == "decline":
                await self._defer_skills()
            else:
                await self._repeat_prompt()
            return
        if self._auth_status_after_code is not None:
            intent, _ = await resolve_skill_retry(
                self.conn, text, operation=_prompt("auth.result.retry_status_operation")
            )
            if intent == "retry":
                await self._resume_auth(after_code=self._auth_status_after_code)
            else:
                await self._repeat_prompt()
            return
        if self.state == self.GREET:
            await self._on_greet(text)
        elif self.state == self.CONFIRM_GREET:
            await self._on_confirm_greet(text)
        elif self.state == self.ASK_PHONE:
            await self._on_phone(text)
        elif self.state == self.CONFIRM_PHONE:
            await self._on_confirm_phone(text)
        elif self.state == self.RETRY_SMS:
            await self._on_retry_sms(text)
        elif self.state == self.ASK_CODE:
            await self._on_code(text)
        elif self.state == self.RETRY_AUTH_SUMMARY:
            await self._on_auth_summary(text)
        elif self.state == self.RETRY_SKILLS_COMPLETE:
            await self._on_retry_skills_complete(text)
        elif self.state == self.ASK_NICKNAME:
            await self._on_nickname(text)
        elif self.state == self.CONFIRM_NICKNAME:
            await self._on_confirm_nickname(text)
        elif self.state == self.ASK_AUTH_CONSENT:
            await self._on_auth_consent(text)
        elif self.state == self.ASK_PERSONA:
            await self._on_persona(text)
        elif self.state == self.CONFIRM_PERSONA:
            await self._on_confirm_persona(text)
        elif self.state == self.ASK_SUPPLEMENT:
            await self._on_supplement(text)
        elif self.state == self.CONFIRM_SUPPLEMENT:
            await self._on_confirm_supplement(text)
        elif self.state == self.RETRY_SKILLS:
            await self._on_retry_skills(text)
        elif self.state == self.ASK_AUTH_CODE:
            await self._on_auth_code(text)
        elif self.state == self.ASK_AUTH_OAUTH:
            await self._on_auth_oauth(text)
        elif self.state == self.CONFIRM_UNBIND:
            await self._on_confirm_unbind(text)

    async def _skip_current_step(self):
        if self.state in (self.GREET, self.CONFIRM_GREET) and self._skippable["greeting"]:
            self.owner_title = None
            await self._begin_phone()
        elif self.state in (self.ASK_NICKNAME, self.CONFIRM_NICKNAME) and self._skippable["nickname"]:
            self.nickname = "助手"
            await self._commit_nickname()
        elif self.state in (self.ASK_PERSONA, self.CONFIRM_PERSONA) and self._skippable["persona"]:
            if not self.persona_templates and not await self._load_persona_templates():
                return True
            self.persona_name = self.persona_templates[0]
            self._use_persona_voice(self.persona_name)
            await self._ask_supplement()
        elif self.state in (self.ASK_SUPPLEMENT, self.CONFIRM_SUPPLEMENT) and self._skippable["supplement"]:
            self.supplement_parts = []
            await self._finish_supplement()
        elif self.state in (self.OFFER_SKILLS, self.RETRY_SKILLS) and self._skippable["skills"]:
            await self._defer_skills()
        elif self.state == self.ASK_AUTH_CONSENT and self._skippable["authorization"]:
            await self._defer_authorization()
        else:
            return False
        return True

    def _invalidate_phone_wait(self):
        self._phone_epoch += 1
        task = self._phone_wait_task
        self._phone_wait_task = None
        if task is not None and not task.done():
            task.cancel()

    def _schedule_phone_wait(self):
        self._invalidate_phone_wait()
        epoch = self._phone_epoch
        self._phone_wait_task = asyncio.create_task(self._phone_wait(epoch))

    async def _phone_wait(self, epoch):
        """按麦克风静音计时。用户还在说，或只是换气，就不播报。"""
        quiet_since = time.monotonic()
        try:
            while True:
                await asyncio.sleep(0.2)
                if epoch != self._phone_epoch or self.state != self.ASK_PHONE:
                    return
                speaking = bool(getattr(self.conn, "client_have_voice", False))
                last_voice = getattr(self.conn, "vad_last_voice_time", 0) or 0
                if speaking or (last_voice and time.time() * 1000 - last_voice < 1000):
                    quiet_since = None
                    continue
                if quiet_since is None:
                    quiet_since = time.monotonic()
                if time.monotonic() - quiet_since >= PHONE_PAUSE_SECONDS:
                    break
        except asyncio.CancelledError:
            return
        if epoch != self._phone_epoch or self.state != self.ASK_PHONE or self._giving_up:
            return
        if not self.phone_digits:
            await self._prompt_and_listen(_speech("phone.unclear"))
            return
        missing = 11 - len(self.phone_digits)
        await self._prompt_and_listen(_speech("phone.missing_digits", count=spoken_count(missing)))

    def _confirm_enabled(self):
        """系统参数 server.voice_activation.confirm_enabled；缺省或非 false 都开确认。"""
        server = (getattr(self.conn, "config", None) or {}).get("server") or {}
        voice = server.get("voice_activation") if isinstance(server, dict) else None
        if not isinstance(voice, dict):
            return True
        value = voice.get("confirm_enabled", True)
        if isinstance(value, bool):
            return value
        return str(value).strip().lower() not in {"0", "false", "no", "off"}

    async def _accept_phone(self, phone):
        self._invalidate_phone_wait()
        self.phone_digits = ""
        self.phone = phone
        if self._confirm_enabled():
            self.state = self.CONFIRM_PHONE
            await self._say(_speech("phone.confirm", phone=spoken_digits(phone)))
            return
        await self._send_sms()

    async def _start_phone(self):
        """进入报号；未设置的称呼留到取名后补问。"""
        self.state = self.ASK_PHONE
        self.phone_digits = ""
        await self._prompt_and_listen(_speech("phone.ask_after_greeting"))

    async def _proceed_after_greet(self):
        await self._begin_phone()

    async def _on_greet(self, text):
        title = await extract_owner_title(self.conn, text, self._skippable["greeting"])
        if title is REPEAT:
            await self._repeat_prompt()
            return
        if title is SKIP and self._skippable["greeting"]:
            await self._begin_phone()
            return
        if title and title is not SKIP:
            self.owner_title = title
            if self._confirm_enabled():
                self.state = self.CONFIRM_GREET
                await self._say(_speech("greeting.confirm_title", title=title))
                return
            await self._proceed_after_greet()
            return
        await self._say(_speech("greeting.ask_title"))

    async def _on_confirm_greet(self, text):
        intent, title = await confirm_turn(
            self.conn, text, _prompt("greeting.confirm_subject", title=self.owner_title)
        )
        if intent == "repeat":
            await self._repeat_prompt()
            return
        if title and title != self.owner_title:
            self.owner_title = title
            await self._say(_speech("greeting.confirm_title", title=self.owner_title))
            return
        if intent == "accept" or title == self.owner_title:
            await self._proceed_after_greet()
            return
        if intent == "decline":
            self.owner_title = None
            self.state = self.GREET
            await self._say(_speech("greeting.ask_title"))
            return
        await self._say(_speech("greeting.clarify_title", title=self.owner_title))

    async def _on_phone(self, text):
        self._invalidate_phone_wait()
        intent, digits = await resolve_phone_turn(self.conn, text, _prompt("phone.input_stage"))
        if intent == "repeat":
            await self._repeat_prompt()
            return
        if intent == "restart":
            await self._start_phone()
            return
        if intent != "phone" or not digits:
            self._schedule_phone_wait()
            return
        if is_mobile_phone(digits):
            await self._accept_phone(digits)
            return
        self.phone_digits += digits
        if len(self.phone_digits) > 11 or not self.phone_digits.startswith("1"):
            self.phone_digits = ""
            await self._prompt_and_listen(_speech("phone.start_over"))
        elif len(self.phone_digits) == 11:
            await self._accept_phone(self.phone_digits)
        else:
            self._schedule_phone_wait()

    async def _on_confirm_phone(self, text):
        intent, digits = await resolve_phone_turn(self.conn, text, _prompt("phone.confirm_stage"))
        if intent in {"phone", "last_digit"}:
            corrected = self.phone[:-1] + digits if intent == "last_digit" and self.phone and len(digits) == 1 else digits
            if is_mobile_phone(corrected):
                await self._accept_phone(corrected)
            else:
                await self._repeat_prompt()
            return
        if intent == "repeat":
            await self._repeat_prompt()
            return
        if intent == "decline":
            self.phone = None
            self.phone_digits = ""
            self._sms_retry_action = None
            self._retry_bind_code = None
            self.state = self.ASK_PHONE
            await self._prompt_and_listen(_speech("phone.correct_number"))
            return
        if intent != "accept":
            await self._repeat_prompt()
            return
        await self._send_sms()

    async def _send_sms(self, resending=False):
        if not resending and await self._run_custom_before("sms"):
            return
        try:
            await self._post(
                "/device/voice-activation/sms",
                {"macAddress": self._mac(), "phone": self.phone},
            )
        except Exception as exc:
            self.conn.logger.bind(tag=TAG).warning("发送绑定验证码失败")
            error_code = getattr(exc, "code", None)
            details = getattr(exc, "data", None)
            self._sms_retry_action = "resend" if resending and error_code != VOICE_SMS_COOLDOWN else None
            self._retry_bind_code = None
            if error_code == VOICE_SMS_COOLDOWN:
                self._sms_retry_action = "cooldown"
                self.state = self.ASK_CODE if resending else self.RETRY_SMS
                seconds = self._sms_cooldown_remaining(details)
                if seconds is None:
                    self.conn.logger.bind(tag=TAG).warning("绑定验证码冷却响应缺少有效剩余秒数")
                hint = (
                    _speech("sms.cooldown_seconds", seconds=seconds)
                    if seconds is not None
                    else _speech("sms.cooldown_unknown")
                )
                await self._say(hint + _speech("sms.cooldown_instruction"))
            else:
                self.state = self.ASK_CODE if resending else self.RETRY_SMS
                await self._say(_speech("sms.send_failed"))
            return
        self._last_sms_send = (self.phone, time.monotonic())
        self._sms_retry_action = None
        self._retry_bind_code = None
        self.state = self.ASK_CODE
        self.conn.last_activity_time = time.time() * 1000
        if resending:
            await self._say(_speech("sms.resent"))
        else:
            await self._say(_speech("sms.sent"))

    def _sms_cooldown_remaining(self, details):
        seconds = details.get("retryAfterSeconds") if isinstance(details, dict) else None
        if isinstance(seconds, str) and re.fullmatch(r"[0-9]{1,2}", seconds):
            seconds = int(seconds)
        if type(seconds) is int and 0 < seconds <= VOICE_SMS_COOLDOWN_SECONDS:
            return seconds
        if self._last_sms_send and self._last_sms_send[0] == self.phone:
            elapsed = time.monotonic() - self._last_sms_send[1]
            remaining = math.ceil(VOICE_SMS_COOLDOWN_SECONDS - elapsed)
            if remaining > 0:
                self.conn.logger.bind(tag=TAG).info(
                    f"绑定验证码冷却响应缺少有效剩余秒数，使用会话估算: remaining={remaining}s"
                )
                return remaining
        return None

    async def _on_retry_sms(self, text):
        waiting_for_cooldown = self._sms_retry_action == "cooldown"
        retry = None if waiting_for_cooldown else _prompt("sms.resend_operation")
        action, _ = await resolve_sms_reply(self.conn, text, retry=retry)
        if action == "restart":
            self.phone = None
            self._sms_retry_action = None
            await self._start_phone()
        elif action == "resend" or (action == "accept" and not waiting_for_cooldown):
            await self._send_sms()
        else:
            await self._repeat_prompt()

    async def _on_code(self, text):
        retry = None
        if self._sms_retry_action == "resend":
            retry = _prompt("sms.resend_operation")
        elif self._sms_retry_action == "verify":
            retry = _prompt("sms.verify_operation")
        action, code = await resolve_sms_reply(self.conn, text, retry=retry)
        if action == "repeat":
            await self._repeat_prompt()
            return
        if action == "resend":
            await self._send_sms(resending=True)
            return
        if action == "restart":
            self.phone = None
            self.phone_digits = ""
            self._sms_retry_action = None
            self._retry_bind_code = None
            self.state = self.ASK_PHONE
            await self._prompt_and_listen(_speech("phone.correct_number"))
            return
        if action == "code" and not code:
            self._sms_retry_action = None
            self._retry_bind_code = None
            await self._say(_speech("sms.incomplete"))
            return
        if action == "accept" and self._sms_retry_action == "resend":
            await self._send_sms(resending=True)
            return
        if action == "accept" and self._sms_retry_action == "verify":
            code = self._retry_bind_code
        elif action != "code":
            await self._repeat_prompt()
            return
        self._sms_retry_action = None
        self._retry_bind_code = None
        try:
            await self._post(
                "/device/voice-activation/bind",
                {"macAddress": self._mac(), "phone": self.phone, "code": code, "ownerTitle": self.owner_title},
            )
        except Exception as exc:
            self.conn.logger.bind(tag=TAG).warning("语音绑定校验失败")
            error_code = getattr(exc, "code", None)
            if error_code in {VOICE_SMS_EXPIRED, VOICE_SMS_ATTEMPTS_EXHAUSTED}:
                self._sms_retry_action = "resend"
                await self._say(_speech("sms.expired"))
            elif error_code == SMS_CODE_ERROR:
                await self._say(_speech("sms.invalid"))
            else:
                self._sms_retry_action = "verify"
                self._retry_bind_code = code
                await self._say(_speech("sms.verify_failed"))
            return
        try:
            ready = await self.conn.complete_voice_bind_setup()
        except Exception as exc:
            self.conn.logger.bind(tag=TAG).warning(f"绑定后加载配置失败: {exc}")
            ready = False
        if not ready:
            self.conn.voice_activation_handler = None
            await self._say(_speech("sms.finish.reconnect_after_bind"))
            return
        self.stage = "nickname"
        self.state = self.ASK_NICKNAME
        self.announce_bind_success = True
        await self.start()

    async def _propose_nickname(self, nickname, prompt):
        self._nickname_misses = 0
        self.nickname = nickname
        if self._confirm_enabled():
            self.state = self.CONFIRM_NICKNAME
            await self._say(prompt)
            return
        await self._commit_nickname()

    async def _on_nickname(self, text):
        nickname = await extract_nickname(self.conn, text)
        if nickname is SUGGEST_NAME:
            await self._propose_nickname("小七", _speech("nickname.suggest"))
            return
        if nickname is REPEAT:
            await self._repeat_prompt()
            return
        if nickname is SKIP:
            if self._skippable["nickname"]:
                await self._skip_nickname()
            else:
                await self._say(_speech("nickname.ask_again"))
            return
        if not nickname:
            self._nickname_misses += 1
            await self._say(self._nickname_retry_hint())
            return
        await self._propose_nickname(nickname, _speech("nickname.confirm", nickname=nickname))

    def _nickname_retry_hint(self):
        index = min(max(self._nickname_misses, 1), 3)
        return _speech(f"nickname.retry_{index}")

    async def _skip_nickname(self):
        """用户明确放弃设置时给一个出口：默认开启确认时可改口；关掉确认则直接提交。

        后端靠 saveNickname 把 onboarding 从 nickname 推进到 role，
        关掉确认时也必须走 _commit_nickname，不能只切本地状态。
        """
        await self._propose_nickname("助手", _speech("nickname.confirm_default"))

    async def _on_confirm_nickname(self, text):
        intent, nickname = await confirm_turn(
            self.conn, text, _prompt("nickname.confirm_subject", nickname=self.nickname)
        )
        if intent == "repeat":
            await self._repeat_prompt()
            return
        if nickname and nickname != self.nickname:
            self.nickname = nickname
            await self._say(_speech("nickname.confirm", nickname=self.nickname))
            return
        if intent == "accept" or nickname == self.nickname:
            await self._commit_nickname()
            return
        if intent == "decline":
            self.nickname = None
            self._nickname_misses = 0
            self.state = self.ASK_NICKNAME
            await self._say(_speech("nickname.ask_again"))
            return
        await self._repeat_prompt()

    async def _commit_nickname(self):
        try:
            await self._post(
                "/device/voice-activation/nickname",
                {"macAddress": self._mac(), "nickname": self.nickname},
            )
        except Exception as exc:
            self.conn.logger.bind(tag=TAG).warning(f"设置昵称失败: {exc}")
            await self._say(_speech("nickname.save_failed", nickname=self.nickname))
            return
        await self.conn.refresh_agent_prompt()
        if self._profile_rebind:
            await self._finish_profile_rebind(_speech("nickname.changed", nickname=self.nickname))
            return
        # 二次确认关掉时也会复述，这句不是再问一次。
        await self._say(_speech("nickname.saved", nickname=self.nickname))
        self.stage = "role"
        self.conn.voice_onboarding = "role"
        await self._begin_persona()

    async def _begin_persona(self):
        if await self._run_custom_before("persona"):
            return
        self.persona_name = None
        self.state = self.ASK_PERSONA
        if not await self._load_persona_templates():
            return
        await self._say(self._persona_menu())

    async def _load_persona_templates(self):
        for attempt in range(2):
            try:
                payload = await self._post(
                    "/device/voice-activation/role/templates",
                    {"macAddress": self._mac()},
                )
                break
            except Exception as exc:
                self.conn.logger.bind(tag=TAG).warning(f"读取性格模板失败: {exc}")
                if attempt == 0:
                    await self._say(_speech("persona.load_retry"))
                    await self._wait_spoken()
                else:
                    await self._pause(_speech("persona.unavailable"))
                    return False
        names, voices = parse_persona_catalog(payload)
        if not names:
            await self._pause(_speech("persona.unavailable"))
            return False
        self.persona_templates = names
        self.persona_voices = voices
        return True

    def _persona_menu(self):
        return persona_menu(self.persona_templates)

    def _keeps_current_persona(self, name):
        """列表第一个是当前默认性格，选它等于不换模板。"""
        return bool(self.persona_templates) and name == self.persona_templates[0]

    def _persona_confirm_text(self):
        if self._keeps_current_persona(self.persona_name):
            return _speech("persona.keep_confirm", persona=self.persona_name)
        return _speech("persona.confirm", persona=self.persona_name)

    def _use_persona_voice(self, name):
        voice = (self.persona_voices or {}).get(name)
        if not apply_persona_voice(getattr(self.conn, "tts", None), voice):
            return
        self.conn.logger.bind(tag=TAG).info(f"性格模板 {name} 切换音色: {voice}")

    async def _on_persona(self, text):
        if not self.persona_templates and not await self._load_persona_templates():
            return
        await self._handle_persona_turn(text)

    async def _on_confirm_persona(self, text):
        await self._handle_persona_turn(text, candidate=self.persona_name)

    async def _handle_persona_turn(self, text, candidate=None):
        matched = await resolve_persona(self.conn, text, self.persona_templates, candidate)
        if matched is REPEAT:
            await self._repeat_prompt()
        elif matched == ("out_of_range", None):
            count = spoken_count(len(self.persona_templates))
            await self._say(_speech("persona.out_of_range", count=count))
        elif candidate and matched == ("accept", None):
            await self._ask_supplement()
        elif candidate and matched == ("decline", None):
            await self._reask_persona()
        elif isinstance(matched, str):
            self.persona_name = matched
            self._use_persona_voice(matched)
            if self._confirm_enabled():
                self.state = self.CONFIRM_PERSONA
                await self._say(self._persona_confirm_text())
            else:
                await self._ask_supplement()
        else:
            await self._repeat_prompt()

    async def _reask_persona(self):
        self.persona_name = None
        self.state = self.ASK_PERSONA
        await self._say(_speech("persona.retry_prefix") + self._persona_menu())

    async def _ask_supplement(self):
        """补充常常不止一句。先说清结束方式：说完请说「没有了」。"""
        if await self._run_custom_before("supplement"):
            return
        self.state = self.ASK_SUPPLEMENT
        self.supplement_parts = []
        await self._say(_speech("supplement.ask"))

    def _supplement_text(self):
        return "。".join(self.supplement_parts)

    def _add_supplement(self, content):
        """后端最多收八十个字，超了就不记这一句。"""
        if not content or len("。".join(self.supplement_parts + [content])) > _SUPPLEMENT_LIMIT:
            return False
        self.supplement_parts.append(content)
        return True

    async def _on_supplement(self, text):
        action, content = await resolve_supplement_turn(self.conn, text, self._supplement_text())
        if action == "repeat":
            await self._repeat_prompt()
            return
        if action == "end":
            await self._finish_supplement()
            return
        if action == "continue":
            await self._say(_speech("supplement.ready"))
            return
        if action == "edit" and content:
            if len(content) > _SUPPLEMENT_LIMIT:
                await self._say(_speech("supplement.edit_too_long"))
                return
            self.supplement_parts = [content]
            await self._say(_speech("supplement.edited"))
            return
        if action != "content" or not content:
            await self._say(_speech("supplement.unclear"))
            return
        if not self._add_supplement(content):
            await self._say(_speech("supplement.limit"))
            return
        await self._say(_speech("supplement.recorded"))

    async def _finish_supplement(self):
        # 性格模板已确认过；补充说完（有或没有）直接写入，不再回读二次确认。
        if not self.supplement_parts and not self._skippable["supplement"]:
            await self._say(_speech("supplement.required"))
            return
        await self._save_role(self._supplement_text())

    async def _on_confirm_supplement(self, text):
        intent, content = await resolve_supplement_confirm(self.conn, text, self._supplement_text())
        if intent == "repeat":
            await self._repeat_prompt()
            return
        if intent == "accept":
            await self._finish_supplement()
            return
        if intent == "restart":
            self.supplement_parts = []
            self.state = self.ASK_SUPPLEMENT
            await self._say(_speech("supplement.restart"))
            return
        if intent == "more":
            self.state = self.ASK_SUPPLEMENT
            if not content:
                await self._say(_speech("supplement.more"))
            elif not self._add_supplement(content):
                await self._say(_speech("supplement.limit"))
            else:
                await self._say(_speech("supplement.recorded"))
            return
        await self._repeat_prompt()

    async def _save_role(self, supplement):
        try:
            if self._supplement_only:
                await self._post(
                    "/device/voice-activation/role/supplement",
                    {"macAddress": self._mac(), "supplement": supplement},
                )
            else:
                await self._post(
                    "/device/voice-activation/role",
                    {
                        "macAddress": self._mac(),
                        "ownerTitle": self.owner_title or _OWNER_DEFAULT,
                        "templateName": self.persona_name,
                        "supplement": supplement,
                    },
                )
        except Exception as exc:
            self.conn.logger.bind(tag=TAG).warning(f"保存角色设定失败: {exc}")
            await self._say(_speech("supplement.finish.save_failed"))
            return
        await self.conn.refresh_agent_prompt()
        if self._profile_rebind:
            if self._supplement_only:
                await self._finish_profile_rebind(_speech("supplement.changed"))
            else:
                await self._finish_profile_rebind(_speech("persona.changed", persona=self.persona_name))
            return
        self.conn.voice_onboarding = "skills"
        self.stage = "skills"
        self.include_auth = True
        self.ask_auth_consent = True
        self._reboot_after_general = True
        await self._advance_after_skill_prompt(_speech("supplement.finish.saved"), self._announce_skills)

    async def _finish_profile_rebind(self, message):
        """换昵称、换性格或改补充完成后，卸掉临时会话，回到日常聊天。"""
        task = self._idle_task
        if task is not None and not task.done():
            task.cancel()
        if getattr(self.conn, "voice_activation_handler", None) is self:
            self.conn.voice_activation_handler = None
        summary = (message or "").strip() or _speech("common.profile_changed")
        if not summary.endswith("。"):
            summary += "。"
        await self._say(summary + _speech("common.chat_ready"))

    async def _announce_skills(self):
        await self._advance_after_skill_prompt(_speech("skills.next"), self._bind_skills)

    def _skills_quiet(self):
        """用户已经跳过一次。唤醒后的自动重试失败不再出声。用户主动说绑定技能时要播报。"""
        if self._announce_skill_failure or getattr(self.conn, "speak_skill_failure", False):
            return False
        return getattr(self.conn, "voice_onboarding", None) == "skills_quiet"

    async def _speak_if_user_requests_skills(self, text):
        """静默重试进行中，用户又说了绑定技能：这次失败要说出来。"""
        if (self.stage != "skills" or self.state == self.RETRY_SKILLS_COMPLETE
                or getattr(self.conn, "voice_onboarding", None) != "skills_quiet"):
            return False
        request = await resolve_skills_request(self.conn, text)
        if not request:
            return False
        intent, services = request
        if intent == "blocked":
            await self._say(_blocked_skill_prompt(services))
            return True
        named = self.named_auth_pairs(services)
        self.include_auth = True
        self._named_services = [service for service, _ in named] or None
        self.ask_auth_consent = not named
        if named or intent == "rebind":
            self.rebind_auth = True
        self._announce_skill_failure = True
        self.conn.speak_skill_failure = True
        self.conn.voice_onboarding = "skills"
        await self._say(
            _direct_rebind_announce(named)
            if named
            else _speech("skills.rebind" if intent == "rebind" else "skills.start")
        )
        if self._skill_bind_inflight:
            return True
        await self._bind_skills()
        return True

    async def _release_quiet_skills(self):
        """静默重试失败：留在聊天里，下次唤醒再试。"""
        self.conn.skills_pending = True
        self.conn.voice_onboarding = None
        self.conn.voice_activation_handler = None
        task = self._idle_task
        if task is not None and not task.done():
            task.cancel()

    async def _bind_skills(self):
        if self._reboot_after_general and not self._skills_quiet() and not self._named_services:
            if await self._run_custom_before("skills"):
                return
            if self._offer_skills_skip and not self._entered_skills:
                self.state = self.OFFER_SKILLS
                await self._repeat_prompt()
                return
        requested = _requested_auth_services({"services": self._named_services or []})
        if requested and not self.named_auth_pairs(requested):
            self._named_services = None
            await self._say(_blocked_skill_prompt(requested))
            return
        self._skill_bind_inflight = True
        try:
            await self._post(
                "/device/voice-activation/skills",
                {"macAddress": self._mac()},
            )
        except Exception as exc:
            self.conn.logger.bind(tag=TAG).warning(f"技能绑定失败: {exc}")
            if self._skills_quiet():
                await self._release_quiet_skills()
                return
            self.state = self.RETRY_SKILLS
            self.conn.skills_pending = True
            self.conn.voice_onboarding = "skills"
            await self._say(_speech("skills.bind_failed"))
            return
        finally:
            self._skill_bind_inflight = False
        if not self.include_auth:
            await self._finish_general_skills()
            return
        self.conn.voice_onboarding = "skills"
        self.conn.skills_pending = True
        self.auth_service = None
        self.auth_label = None
        self.auth_task_id = None
        self.auth_done = []
        self.auth_succeeded = []
        self.auth_failed = []
        self.auth_skipped = []
        await self._begin_authorization()

    async def _begin_authorization(self):
        if (
            self._reboot_after_general and not self._named_services
            and await self._run_custom_before("authorization")
        ):
            return
        named = self.named_auth_pairs(self._named_services)
        self._named_services = None
        self.auth_queue = named or list(self.AUTH_QUEUE)
        if named:
            self.rebind_auth = True
            self.ask_auth_consent = False
        if self.ask_auth_consent:
            self.state = self.ASK_AUTH_CONSENT
            await self._repeat_prompt()
            return
        if named:
            await self._run_next_auth()
            return
        await self._advance_after_skill_prompt(_speech("skills.general_bound"), self._run_next_auth)

    async def _on_auth_consent(self, text):
        mentioned = _mentioned_auth_services(compact_text(unwrap_user_text(text)))
        queue_ids = "、".join(service for service, _ in self.AUTH_QUEUE)
        queue_labels = self._join_skill_names(self._queued_skill_names(), "和")
        data = await _ask_turn_json(
            self.conn,
            _prompt("auth.choose.consent", services=queue_ids),
            text,
            "首次授权确认",
        )
        intent = _intent_of(data, {"accept", "decline", "other", "repeat", "unclear"})
        _log_guide(self.conn, "info", f"首次授权确认: {unwrap_user_text(text)} -> {intent or ''}")
        if intent == "decline" and not await _explicit_skill_refusal(
            self.conn, text, self._queued_skill_names()
        ):
            _log_guide(self.conn, "info", f"首次授权确认: {unwrap_user_text(text)} 不是明确放弃 {queue_labels}")
            intent = "other"
        if intent == "accept":
            if mentioned and all(s in _disabled_auth_services() for s in mentioned):
                await self._say(_blocked_skill_prompt(mentioned))
                return
            requested = _requested_auth_services(data)
            if requested and all(s in _disabled_auth_services() for s in requested):
                await self._say(_blocked_skill_prompt(requested))
                return
            services = _named_auth_services(data)
            if not services:
                await self._repeat_prompt()
                return
            chosen = self.named_auth_pairs(services)
            sequential = [service for service, _ in chosen] == [service for service, _ in self.auth_queue]
            if not sequential:
                self.rebind_auth = True
            self.ask_auth_consent = False
            self.auth_skipped.extend(label for service, label in self.auth_queue if service not in services)
            self.auth_queue = chosen
            await self._run_next_auth()
        elif intent == "decline" and self._skippable["authorization"]:
            await self._defer_authorization()
        elif mentioned and all(service in _disabled_auth_services() for service in mentioned):
            await self._say(_blocked_skill_prompt(mentioned))
        else:
            await self._repeat_prompt()

    async def _defer_authorization(self):
        self.ask_auth_consent = False
        self.auth_skipped.extend(label for _, label in self.auth_queue)
        self.auth_queue.clear()
        skills = self._join_skill_names(self._queued_skill_names(), "和")
        prefix = _speech("auth.choose.deferred", skills=skills)
        if self._reboot_after_general:
            await self._finish_skills_and_reboot(prefix)
        else:
            await self._finish_skills_without_reboot(prefix)

    async def _finish_general_skills(self):
        """通用绑定已完成，但这次不自动开通授权技能。第一次配完仍要重启。"""
        offer = self._join_skill_names(self._queued_skill_names(), "或")
        prefix = _speech("skills.general_bound_offer", skills=offer)
        if self._reboot_after_general:
            await self._finish_skills_and_reboot(prefix)
            return
        if not await self._complete_skills():
            return
        self.conn.voice_onboarding = None
        self.conn.skills_pending = False
        self.conn.voice_activation_handler = None
        task = self._idle_task
        if task is not None and not task.done():
            task.cancel()
        await self._say(prefix)

    def _queued_skill_names(self):
        spoken = {"luckin": "瑞幸", "didi": "滴滴", "tesla": "特斯拉"}
        return [spoken.get(service, label) for service, label in self.AUTH_QUEUE]

    @staticmethod
    def _join_skill_names(names, conj):
        if len(names) <= 1:
            return "".join(names)
        if len(names) == 2:
            return f"{names[0]}{conj}{names[1]}"
        return "、".join(names[:-1]) + conj + names[-1]

    def _auth_consent_prompt(self):
        """征求授权时只提当前依次开通队列里的技能。特斯拉被注释掉就不对用户说。"""
        sms = [label for service, label in self.AUTH_QUEUE if service != "tesla"]
        has_tesla = any(service == "tesla" for service, _ in self.AUTH_QUEUE)
        sentence = _speech("auth.choose.consent_prefix")
        if len(sms) == 1:
            sentence += _speech("auth.choose.consent_sms", skills=sms[0])
        elif len(sms) == 2:
            sentence += _speech("auth.choose.consent_sms_pair", first=sms[0], second=sms[1])
        elif sms:
            sentence += _speech("auth.choose.consent_sms", skills="、".join(sms))
        if sms and has_tesla:
            sentence += _speech("auth.choose.consent_oauth_with_sms")
        elif sms or has_tesla:
            if has_tesla:
                sentence += _speech("auth.choose.consent_oauth")
            else:
                sentence += "。"
        sentence += _speech(
            "auth.choose.consent_ask"
            if self._skippable["authorization"]
            else "auth.choose.consent_required"
        )
        return sentence

    def _mark_auth_failed(self, label):
        name = label or "技能"
        if name not in self.auth_failed:
            self.auth_failed.append(name)

    async def _report_auth_failure(self, label, reason, order_history_confirmed=False):
        self._mark_auth_failed(label)
        notice = _speech("auth.result.failed", skill=label, reason=reason)
        if self.auth_service == "luckin" and not order_history_confirmed:
            notice += _speech("auth.result.luckin_order_hint")
        await self._advance_after_skill_prompt(notice, self._run_next_auth)

    def _auth_finish_prefix(self):
        """汇总开通结果，失败项必须口头提示。"""
        self._prune_disabled_auth()
        parts = []
        if self.auth_done:
            parts.append(_speech("auth.result.summary_done", skills="、".join(self.auth_done)))
        if self.auth_skipped:
            parts.append(_speech("auth.result.summary_skipped", skills="、".join(self.auth_skipped)))
        if self.auth_failed:
            failed = "、".join(self.auth_failed)
            tip = _speech("auth.result.summary_failed", skills=failed)
            parts.append(tip)
        if not parts:
            return _speech("completion.ended")
        return "。".join(parts) + "。"

    async def _run_next_auth(self):
        self._prune_disabled_auth()
        if not self.auth_queue:
            await self._finish_auth_queue()
            return
        service, label = self.auth_queue.pop(0)
        self.auth_service = service
        self.auth_label = label
        self.auth_task_id = None
        if service == "luckin":
            prompt = _speech("auth.sms.start_luckin")
        elif service == "tesla":
            prompt = _speech("auth.web.start_tesla")
        # elif service == "didi":  # 暂时屏蔽滴滴授权播报，保留以便恢复。
        #     prompt = "接下来开通滴滴出行。请准备接收短信验证码，并确认账号已实名、已开通免密支付。"
        else:
            await self._run_next_auth()
            return
        await self._say(prompt)
        await self._wait_spoken()
        try:
            result = await self._post(
                "/device/voice-activation/skills/auth",
                {
                    "macAddress": self._mac(),
                    "service": service,
                    "rebind": bool(self.rebind_auth),
                },
            )
        except Exception as exc:
            self.conn.logger.bind(tag=TAG).warning(f"{label}授权启动失败: {exc}")
            await self._report_auth_failure(label, _speech("auth.result.start_failed"))
            return
        if str((result or {}).get("status") or "") == "already_bound":
            if label not in self.auth_done:
                self.auth_done.append(label)
            await self._advance_after_skill_prompt(_speech("auth.result.already_bound", skill=label), self._run_next_auth)
            return
        await self._handle_auth_result(result or {})

    def _auth_code_rejected(self, result):
        return (result or {}).get("errorCode") == "INVALID_CODE"

    async def _poll_auth(self, after_code=False):
        """登录往往还停在 waiting_code。提交验证码后要继续查，直到成功、失败或验证码被拒。"""
        if await self._skip_disabled_auth():
            return
        label = self.auth_label or "技能"
        oauth = self.auth_service == "tesla"
        self._auth_polling = True
        if after_code:
            wait_seconds = AUTH_CODE_WAIT_SECONDS
        elif oauth:
            wait_seconds = AUTH_OAUTH_WAIT_SECONDS
        else:
            wait_seconds = AUTH_POLL_WAIT_SECONDS
        rounds = max(1, int(wait_seconds / AUTH_POLL_INTERVAL_SECONDS))
        try:
            for _ in range(rounds):
                await asyncio.sleep(AUTH_POLL_INTERVAL_SECONDS)
                if not self.auth_task_id and not oauth:
                    break
                try:
                    payload = {"macAddress": self._mac()}
                    if self.auth_task_id:
                        payload["taskId"] = self.auth_task_id
                    if self.auth_service:
                        payload["service"] = self.auth_service
                    polled = await self._post(
                        "/device/voice-activation/skills/auth/status",
                        payload,
                    )
                except Exception as exc:
                    self.conn.logger.bind(tag=TAG).warning(f"{label}授权状态查询失败: {exc}")
                    await self._wait_for_auth_status_retry(after_code)
                    return
                polled_status = str((polled or {}).get("status") or "")
                if polled_status in {"pending", "waiting_oauth"}:
                    continue
                if (
                    polled_status == "waiting_code"
                    and after_code
                    and not self._auth_code_rejected(polled)
                ):
                    continue
                await self._handle_auth_result(polled or {}, after_code=after_code)
                return
        finally:
            self._auth_polling = False
            if self._oauth_poll_task is asyncio.current_task():
                self._oauth_poll_task = None

        # 超时：先把失败播报完，再切下一项，避免下一项开通提示盖掉这句。
        await self._cancel_auth_task()
        await self._report_auth_failure(label, _speech("auth.result.result_timeout"))

    async def _advance_after_skill_prompt(self, text, advance):
        await self._say(text)
        await self._wait_spoken()
        await advance()

    async def _wait_spoken(self):
        """等这一句开始播完，避免下一句把「已开通」盖掉。"""
        if getattr(self.conn, "tts", None) is None and not getattr(self.conn, "client_is_speaking", False):
            return
        for _ in range(20):
            if self._playback_active() or getattr(self.conn, "client_is_speaking", False):
                break
            await asyncio.sleep(0.05)
        for _ in range(80):
            if not self._playback_active() and not getattr(self.conn, "client_is_speaking", False):
                return
            await asyncio.sleep(0.1)

    async def _recover_stalled_playback(self, sentence_id):
        from core.handle.abortHandle import handleAbortMessage

        if getattr(self.conn, "sentence_id", None) != sentence_id:
            return
        try:
            await asyncio.wait_for(handleAbortMessage(self.conn), PLAYBACK_STOP_TIMEOUT_SECONDS)
        except Exception as exc:
            self.conn.logger.bind(tag=TAG).warning(f"配置播报结束信号发送失败: {exc}")
        finally:
            if getattr(self.conn, "sentence_id", None) == sentence_id:
                self.conn.clearSpeakStatus()

    async def _handle_auth_result(self, result, after_code=False):
        if await self._skip_disabled_auth():
            return
        status = str((result or {}).get("status") or "")
        task_id = (result or {}).get("taskId")
        label = self.auth_label or "技能"
        if task_id:
            self.auth_task_id = task_id

        if status == "waiting_code":
            if after_code and not self._auth_code_rejected(result):
                await self._poll_auth(after_code=True)
                return
            self.state = self.ASK_AUTH_CODE
            self.conn.last_activity_time = time.time() * 1000
            if after_code:
                await self._say(_speech("sms.invalid"))
            else:
                await self._say(_speech("auth.sms.ask_code", skill=label))
            return

        if status == "waiting_oauth":
            self.state = self.ASK_AUTH_OAUTH
            self.conn.last_activity_time = time.time() * 1000
            self._log_tesla_auth_url((result or {}).get("authUrl"))
            await self._say(_speech("auth.web.oauth_sent"))
            self._start_oauth_poll()
            return

        if status == "done":
            if label not in self.auth_succeeded:
                self.auth_succeeded.append(label)
            if label not in self.auth_done:
                self.auth_done.append(label)
            await self._advance_after_skill_prompt(_speech("auth.result.bound", skill=label), self._run_next_auth)
            return

        if status == "already_bound":
            if label not in self.auth_done:
                self.auth_done.append(label)
            await self._advance_after_skill_prompt(_speech("auth.result.bound", skill=label), self._run_next_auth)
            return

        if status in ("failed", "skipped"):
            if status == "skipped":
                if label not in self.auth_skipped:
                    self.auth_skipped.append(label)
                notice = _speech("auth.result.skipped", skill=label)
            else:
                error_code = (result or {}).get("errorCode")
                self.conn.logger.bind(tag=TAG).warning(f"{label}授权失败: error_code={error_code}")
                reasons = {
                    "SCAN_REQUIRED": _speech("auth.result.error_scan_required"),
                    "INVALID_CODE": _speech("auth.result.error_invalid_code"),
                    "TASK_EXPIRED": _speech("auth.result.error_task_expired"),
                    "TASK_NOT_FOUND": _speech("auth.result.error_task_not_found"),
                    "OAUTH_START_FAILED": _speech("auth.result.error_oauth_start_failed"),
                    "SMS_SEND_FAILED": _speech("auth.result.error_sms_send_failed"),
                    "REAL_NAME_REQUIRED": _speech("auth.result.error_real_name_required"),
                    "PASSWORD_FREE_PAYMENT_REQUIRED": _speech("auth.result.error_password_free_payment_required"),
                    "ORDER_HISTORY_REQUIRED": _speech("auth.result.error_order_history_required"),
                }
                reason = reasons.get(error_code)
                used_default_reason = reason is None
                if used_default_reason:
                    reason = {
                        # "didi": "请确认账号是否实名并开通了免密支付",  # 随滴滴入口一起恢复。
                        "luckin": _speech("auth.result.error_luckin"),
                        "tesla": _speech("auth.result.error_tesla"),
                    }.get(self.auth_service, _speech("auth.result.error_generic"))
                order_history_confirmed = error_code == "ORDER_HISTORY_REQUIRED" or (
                    used_default_reason and self.auth_service == "luckin"
                )
                await self._report_auth_failure(label, reason, order_history_confirmed)
                return
            await self._advance_after_skill_prompt(notice, self._run_next_auth)
            return

        await self._poll_auth(after_code=after_code)

    def _stop_oauth_poll(self):
        task = self._oauth_poll_task
        self._oauth_poll_task = None
        if task is not None and not task.done() and task is not asyncio.current_task():
            task.cancel()

    def _start_oauth_poll(self):
        task = self._oauth_poll_task
        if task is not None and not task.done():
            return
        self._oauth_poll_task = asyncio.create_task(self._poll_auth())

    async def _cancel_auth_task(self):
        self._stop_oauth_poll()
        if not self.auth_task_id:
            return
        try:
            await self._post(
                "/device/voice-activation/skills/auth/cancel",
                {"macAddress": self._mac(), "taskId": self.auth_task_id},
            )
        except Exception as exc:
            self.conn.logger.bind(tag=TAG).info(f"取消授权任务失败: {exc}")
        self.auth_task_id = None

    async def _on_auth_code(self, text):
        if await self._skip_disabled_auth():
            return
        label = self.auth_label or "技能"
        action, code = await resolve_auth_reply(self.conn, text)
        if action in {"skip", "skip_all"} and not self._skippable["authorization"]:
            await self._repeat_prompt()
            return
        if action == "repeat":
            await self._repeat_prompt()
            return
        if action == "rebind":
            self.rebind_auth = True
            await self._cancel_auth_task()
            self.auth_queue = list(self.AUTH_QUEUE)
            await self._advance_after_skill_prompt(_speech("skills.rebind"), self._run_next_auth)
            return
        if action == "skip_all":
            await self._cancel_auth_task()
            self.auth_skipped.extend([label, *(name for _, name in self.auth_queue)])
            self.auth_queue.clear()
            await self._run_next_auth()
            return
        if action == "skip":
            await self._cancel_auth_task()
            if label not in self.auth_skipped:
                self.auth_skipped.append(label)
            await self._advance_after_skill_prompt(_speech("auth.result.skipped", skill=label), self._run_next_auth)
            return
        if action == "resend":
            await self._say(_speech("auth.sms.code_resend_hint"))
            return
        if action == "code" and not code:
            await self._say(_speech("auth.sms.code_incomplete", skill=label))
            return
        if action != "code":
            await self._repeat_prompt()
            return
        if not self.auth_task_id:
            await self._report_auth_failure(label, _speech("auth.result.error_task_not_found"))
            return
        try:
            result = await self._post(
                "/device/voice-activation/skills/auth/code",
                {
                    "macAddress": self._mac(),
                    "taskId": self.auth_task_id,
                    "code": code,
                },
            )
        except Exception as exc:
            self.conn.logger.bind(tag=TAG).warning(f"{label}提交验证码失败: {exc}")
            await self._say(_speech("auth.sms.code_submit_failed"))
            return
        status = str((result or {}).get("status") or "")
        if status == "done":
            await self._handle_auth_result(result or {})
            return
        if status == "waiting_code" and self._auth_code_rejected(result):
            self.state = self.ASK_AUTH_CODE
            await self._say(_speech("sms.invalid"))
            return
        if status in ("failed", "skipped"):
            await self._handle_auth_result(result or {})
            return
        # 验证码已收下。登录完成前状态常常仍是 waiting_code，不能再把要验证码的那句说一遍。
        await self._advance_after_skill_prompt(
            _speech("auth.sms.code_processing"),
            partial(self._handle_auth_result, result or {}, after_code=True),
        )

    async def _on_auth_oauth(self, text):
        if await self._skip_disabled_auth():
            return
        label = self.auth_label or "特斯拉"
        action = await resolve_oauth_reply(self.conn, text)
        if action in {"skip", "skip_all"} and not self._skippable["authorization"]:
            await self._repeat_prompt()
            return
        if action == "repeat":
            await self._repeat_prompt()
            return
        if action == "rebind":
            self.rebind_auth = True
            await self._cancel_auth_task()
            self.auth_queue = list(self.AUTH_QUEUE)
            await self._advance_after_skill_prompt(_speech("skills.rebind"), self._run_next_auth)
            return
        if action == "skip_all":
            await self._cancel_auth_task()
            self.auth_skipped.extend([label, *(name for _, name in self.auth_queue)])
            self.auth_queue.clear()
            await self._run_next_auth()
            return
        if action == "skip":
            await self._cancel_auth_task()
            if label not in self.auth_skipped:
                self.auth_skipped.append(label)
            await self._advance_after_skill_prompt(_speech("auth.result.skipped", skill=label), self._run_next_auth)
            return
        try:
            payload = {"macAddress": self._mac(), "service": self.auth_service or "tesla"}
            result = await self._post(
                "/device/voice-activation/skills/auth/status",
                payload,
            )
        except Exception as exc:
            self.conn.logger.bind(tag=TAG).warning(f"{label}授权状态查询失败: {exc}")
            await self._say(_speech("auth.result.status_failed"))
            return
        status = str((result or {}).get("status") or "")
        if status == "waiting_oauth":
            await self._say(_speech("auth.web.oauth_pending"))
            return
        self._stop_oauth_poll()
        await self._handle_auth_result(result or {})

    async def _on_auth_summary(self, text):
        had_disabled = any(label in _disabled_auth_services().values() for label in self.auth_failed)
        self._prune_disabled_auth()
        if had_disabled and not self.auth_failed:
            await self._finish_auth_outcome()
            return
        failed = [pair for pair in self.AUTH_QUEUE if pair[1] in self.auth_failed]
        options = "、".join(f"{service}={label}" for service, label in failed)
        data = await _ask_turn_json(
            self.conn,
            _prompt("auth.result.retry_failed", options=options),
            text,
            "失败技能重试意图",
        )
        intent = _intent_of(data, {"retry", "skip", "decline", "repeat", "unclear"})
        if intent in {"skip", "decline"}:
            await self._finish_auth_outcome()
            return
        if intent == "retry":
            services = data.get("services")
            requested = [pair for pair in failed if pair[0] in services] if isinstance(services, list) else []
            if requested:
                for _, label in requested:
                    self.auth_failed.remove(label)
                self.auth_queue = requested
                await self._run_next_auth()
                return
        await self._repeat_prompt()

    async def _complete_skills(self, prefix=None):
        if self._reboot_after_general:
            self._completion_prefix = prefix
            if await self._run_custom_before("completion"):
                return False
        try:
            await self._post(
                "/device/voice-activation/skills/complete",
                {"macAddress": self._mac()},
            )
        except Exception as exc:
            self.conn.logger.bind(tag=TAG).warning(f"完成技能引导失败: {exc}")
            self._completion_prefix = prefix
            self.state = self.RETRY_SKILLS_COMPLETE
            self.conn.skills_pending = True
            await self._repeat_prompt()
            return False
        return True

    async def _on_retry_skills_complete(self, text):
        intent, _ = await resolve_skill_retry(self.conn, text)
        if intent == "retry":
            await self._resume_skills_completion()
        elif intent == "skip":
            await self._pause(_speech("completion.progress_paused"))
        else:
            await self._repeat_prompt()

    async def _resume_skills_completion(self):
        if self._completion_prefix is None:
            await self._finish_general_skills()
        elif self._reboot_after_complete:
            await self._finish_skills_and_reboot(self._completion_prefix)
        else:
            await self._finish_skills_without_reboot(self._completion_prefix)

    async def _finish_auth_queue(self):
        if self.auth_failed:
            self.state = self.RETRY_AUTH_SUMMARY
            await self._repeat_prompt()
            return
        await self._finish_auth_outcome()

    async def _finish_auth_outcome(self):
        """第一次配完通用技能必须重启。之后重配授权技能时，只有新开通成功才重启。"""
        prefix = self._auth_finish_prefix()
        if self.auth_succeeded or self._reboot_after_general:
            await self._finish_skills_and_reboot(prefix)
            return
        await self._finish_skills_without_reboot(prefix)

    async def _finish_skills_without_reboot(self, prefix=""):
        self._reboot_after_complete = False
        if not await self._complete_skills(prefix):
            return
        await self._leave_skills_chat(prefix)

    async def _leave_skills_chat(self, prefix):
        self.conn.voice_onboarding = None
        self.conn.skills_pending = False
        self.conn.voice_activation_handler = None
        task = self._idle_task
        if task is not None and not task.done():
            task.cancel()
        summary = (prefix or "").strip() or _speech("completion.ended")
        if not summary.endswith("。"):
            summary += "。"
        await self._say(summary + _speech("common.chat_ready"))

    async def _finish_skills_and_reboot(self, prefix=""):
        """后台确认完成后，播报并重启设备以加载 MCP 工具。"""
        self._reboot_after_complete = True
        if not await self._complete_skills(prefix):
            return
        self.conn.voice_onboarding = None
        self.conn.skills_pending = False
        self.state = self.REBOOTING
        summary = (prefix or "").strip() or _speech("completion.ended")
        if not summary.endswith("。"):
            summary += "。"
        await self._say(summary + _speech("completion.rebooting"))
        await self._reboot_device()

    async def _on_retry_skills(self, text):
        if self._skills_quiet():
            return
        intent, rebind = await resolve_skill_retry(self.conn, text)
        if intent == "repeat":
            await self._repeat_prompt()
            return
        if intent == "skip" and self._skippable["skills"]:
            await self._defer_skills()
            return
        if intent == "retry":
            if rebind:
                self.rebind_auth = True
            await self._bind_skills()
            return
        await self._repeat_prompt()

    async def _defer_skills(self):
        # 下次唤醒只重试通用绑定，授权技能要用户再说「绑定技能」。
        try:
            await self._post(
                "/device/voice-activation/skills/defer",
                {"macAddress": self._mac()},
            )
        except Exception as exc:
            _log_guide(self.conn, "warning", f"记录跳过技能绑定失败: {exc}")
            await self._say(_speech("skills.defer_failed"))
            return
        self.conn.voice_activation_handler = None
        self.conn.voice_onboarding = None
        self.conn.skills_pending = True
        if self._idle_task is not None:
            self._idle_task.cancel()
        await self._say(_speech("skills.skipped"))

    async def ask_unbind_confirm(self):
        """播报一组 4 位验证码。已经在等复述时，再念同一组。"""
        if self.state != self.CONFIRM_UNBIND:
            self._state_before_unbind = self.state
            self._unbind_code = _new_unbind_code()
        elif not self._unbind_code:
            self._unbind_code = _new_unbind_code()
        self.state = self.CONFIRM_UNBIND
        await self._say(_unbind_challenge_prompt(self._unbind_code))

    async def _on_confirm_unbind(self, text):
        decision = _unbind_confirm_decision(text)
        heard = _unbind_repeated_code(text)
        _log_guide(
            self.conn, "info",
            f"解绑确认: {unwrap_user_text(text)} -> {decision} code={heard or ''}",
        )
        if decision == "decline":
            await self._cancel_unbind()
            return
        if decision == "repeat":
            await self._say(_unbind_challenge_prompt(self._unbind_code))
            return
        if heard and heard == self._unbind_code:
            await self.perform_unbind()
            return
        self._unbind_code = _new_unbind_code()
        await self._say(_unbind_challenge_prompt(self._unbind_code, incorrect=True))

    async def _cancel_unbind(self):
        await self._say(_speech("unbind.cancelled"))
        if self._unbind_standalone:
            self._drop_standalone_unbind()
            return
        self.state = self._state_before_unbind or self.RETRY_SKILLS

    def _drop_standalone_unbind(self):
        if not self._unbind_standalone:
            return
        if getattr(self.conn, "voice_activation_handler", None) is self:
            self.conn.voice_activation_handler = None

    async def perform_unbind(self):
        """删掉 portal 里的智能体、技能、设备，再从账号里去掉这台设备。都成功后才重启。"""
        self._busy = True
        try:
            if not await _verify_unbind_sms(self):
                self._drop_standalone_unbind()
                return
            try:
                await self._post(
                    "/device/voice-activation/unbind",
                    {"macAddress": self._mac()},
                )
            except Exception as exc:
                self.conn.logger.bind(tag=TAG).warning(f"解绑失败: {exc}")
                await self._say(_speech("unbind.failed"))
                self._drop_standalone_unbind()
                return
            self.state = self.REBOOTING
            self.conn.voice_onboarding = None
            self.conn.skills_pending = False
            await self._say(_speech("unbind.rebooting"))
            await self._reboot_device(failure_prompt=_speech("unbind.manual_reboot"))
        finally:
            if self.state != self.REBOOTING:
                self._busy = False

    async def _reboot_device(self, failure_prompt=None):
        # 等「配置完毕，设备即将重启」播完再下发，别把提示音掐掉。
        await self._wait_spoken()
        # 工具列表可能还在异步拉取，稍等再匹配
        tool_name = None
        for _ in range(20):
            tool_name = self._find_reboot_tool()
            if tool_name:
                break
            mcp_client = getattr(self.conn, "mcp_client", None)
            if mcp_client is None:
                break
            await asyncio.sleep(0.25)
        if not tool_name:
            available = list(
                (getattr(getattr(self.conn, "mcp_client", None), "name_mapping", None) or {}).values()
            )
            self.conn.logger.bind(tag=TAG).warning(
                f"未找到重启工具，当前设备 MCP 工具: {available}"
            )
            self.conn.voice_activation_handler = None
            self.conn.voice_onboarding = None
            self.conn.skills_pending = False
            await self._say(failure_prompt or _speech("completion.manual_reboot"))
            return
        try:
            from core.providers.tools.device_mcp.mcp_handler import call_mcp_tool

            # 设备马上重启，不必久等结果
            await call_mcp_tool(self.conn, self.conn.mcp_client, tool_name, "{}", timeout=5)
        except Exception as exc:
            self.conn.logger.bind(tag=TAG).warning(f"设备重启未确认: {exc}")
            websocket = getattr(self.conn, "websocket", None)
            if websocket is not None and getattr(websocket, "close_code", None) is None:
                await self._say(_speech("common.reboot_unconfirmed"))
        self.conn.voice_activation_handler = None
        self.conn.voice_onboarding = None
        self.conn.skills_pending = False

    def _find_reboot_tool(self):
        """本设备固件重启工具是 self.qiniu.custom.restart，不是标准 self.reboot。"""
        mcp_client = getattr(self.conn, "mcp_client", None)
        if mcp_client is None:
            return None
        mapping = getattr(mcp_client, "name_mapping", None) or {}
        if not mapping:
            return None

        preferred = (
            "self_qiniu_custom_restart",
            "self.qiniu.custom.restart",
            "self_reboot",
            "self.reboot",
            "reboot",
            "restart",
        )
        for name in preferred:
            if name in mapping:
                return name
            for sanitized, original in mapping.items():
                if name == sanitized or name == original:
                    return sanitized

        for sanitized, original in mapping.items():
            haystack = f"{sanitized} {original}".lower()
            if "wifi" in haystack or "switch" in haystack:
                continue
            if (
                "reboot" in haystack
                or haystack.endswith("restart")
                or ".restart" in (original or "").lower()
                or "_restart" in sanitized
            ):
                return sanitized
        return None

    def _playback_active(self):
        tts = getattr(self.conn, "tts", None)
        if tts is not None and (
            not tts.tts_text_queue.empty() or not tts.tts_audio_queue.empty()
        ):
            return True
        controller = getattr(self.conn, "audio_rate_controller", None)
        if controller is None:
            return False
        if not controller.queue_empty_event.is_set():
            return True
        last_empty = getattr(controller, "_last_queue_empty_time", 0) or 0
        return last_empty > 0 and time.monotonic() - last_empty < 0.6

    async def _repeat_prompt(self):
        if self.state == self.CUSTOM_STEP:
            step = self._current_configured_step()
            if step is None:
                await self._resume_after_custom()
                return
            hint = _speech("custom.skip_hint") if step.skippable else ""
            await self._prompt_and_listen(step.speech["ask"] + hint)
            return
        if self.state == self.OFFER_SKILLS:
            await self._say(_speech("skills.offer"))
            return
        if await self._skip_disabled_auth():
            return
        if self.state == self.RETRY_AUTH_SUMMARY and not self.auth_failed:
            await self._finish_auth_outcome()
            return
        if self._auth_status_after_code is not None:
            await self._say(_speech("auth.result.retry_status"))
            return
        if self.state == self.GREET:
            await self._prompt_and_listen(_speech("greeting.welcome"))
        elif self.state == self.CONFIRM_GREET:
            await self._say(_speech("greeting.confirm_title", title=self.owner_title))
        elif self.state == self.ASK_PHONE:
            if self.phone_digits:
                missing = 11 - len(self.phone_digits)
                await self._prompt_and_listen(_speech("phone.missing_digits", count=spoken_count(missing)))
            else:
                await self._prompt_and_listen(_speech("phone.repeat"))
        elif self.state == self.CONFIRM_PHONE:
            await self._say(_speech("phone.confirm", phone=spoken_digits(self.phone or '')))
        elif self.state == self.RETRY_SMS:
            if self._sms_retry_action == "cooldown":
                await self._say(_speech("sms.cooldown_repeat"))
            else:
                await self._say(_speech("sms.send_failed"))
        elif self.state == self.ASK_CODE:
            if self._sms_retry_action == "resend":
                await self._say(_speech("sms.retry_send"))
            elif self._sms_retry_action == "verify":
                await self._say(_speech("sms.retry_verify"))
            else:
                await self._say(_speech("sms.ask_code"))
        elif self.state == self.ASK_NICKNAME:
            await self._say(_speech("nickname.ask"))
        elif self.state == self.CONFIRM_NICKNAME:
            await self._say(_speech("nickname.confirm", nickname=self.nickname))
        elif self.state == self.ASK_AUTH_CONSENT:
            await self._say(self._auth_consent_prompt())
        elif self.state == self.ASK_PERSONA:
            if self.persona_templates:
                await self._say(self._persona_menu())
            else:
                await self._begin_persona()
        elif self.state == self.CONFIRM_PERSONA:
            await self._say(self._persona_confirm_text())
        elif self.state == self.ASK_SUPPLEMENT:
            if self.supplement_parts:
                await self._say(
                    _speech("supplement.repeat_with_content", supplement=self._supplement_text())
                )
            else:
                await self._say(_speech("supplement.repeat"))
        elif self.state == self.CONFIRM_SUPPLEMENT:
            supplement = self._supplement_text()
            if supplement:
                await self._say(_speech("supplement.confirm", supplement=supplement))
            else:
                await self._say(_speech("supplement.confirm_empty"))
        elif self.state == self.RETRY_SKILLS:
            if self._skills_quiet():
                return
            await self._say(_speech("skills.bind_failed"))
        elif self.state == self.RETRY_SKILLS_COMPLETE:
            await self._say(_speech("completion.progress_save_failed"))
        elif self.state == self.CONFIRM_UNBIND:
            if not self._unbind_code:
                self._unbind_code = _new_unbind_code()
            await self._say(_unbind_challenge_prompt(self._unbind_code))
        elif self.state == self.RETRY_AUTH_SUMMARY:
            failed = "、".join(self.auth_failed)
            done = "、".join(self.auth_done)
            prefix = _speech("auth.result.bound", skill=done) if done else ""
            await self._say(_speech("auth.result.retry_failed", prefix=prefix, skills=failed))
        elif self.state == self.ASK_AUTH_CODE:
            label = self.auth_label or "技能"
            await self._say(_speech("auth.sms.repeat_code", skill=label))
        elif self.state == self.ASK_AUTH_OAUTH:
            await self._say(_speech("auth.web.oauth_sent"))

    async def _send_recognized_text(self, text):
        """把识别文本回给设备。不发 tts start，避免还在收号时设备退出录音。"""
        from core.handle.sendAudioHandle import send_display_message
        from core.utils import textUtils

        display = textUtils.get_string_no_punctuation_or_emoji(text) or text
        try:
            await send_display_message(self.conn, display)
        except Exception as exc:
            self.conn.logger.bind(tag=TAG).warning(f"回传识别文本失败: {exc}")

    def _log_tesla_auth_url(self, auth_url):
        """把 Tesla 授权页打到服务端日志，方便对照运营商改写后的短信。"""
        url = str(auth_url or "").strip()
        if not url:
            return
        self.conn.logger.bind(tag=TAG).info(f"特斯拉授权链接: {url}")

    def _start_idle_watch(self):
        task = self._idle_task
        if task is not None and not task.done():
            return
        self._idle_task = asyncio.create_task(self._watch_idle_then_sleep())

    def _idle_limit_seconds(self):
        config = getattr(self.conn, "config", None) or {}
        try:
            base = int(config.get("close_connection_no_voice_time", 120))
        except (TypeError, ValueError):
            base = 120
        if base <= 0:
            base = 120
        if self.state in (self.ASK_CODE, self.RETRY_SMS, self.ASK_AUTH_OAUTH):
            return max(base, 300)
        return base

    async def _watch_idle_then_sleep(self):
        """用户没说话才计时。我们自己的提示音不算。到点断开识别并让设备休眠。"""
        accumulated = 0.0
        last = time.monotonic()
        try:
            while True:
                await asyncio.sleep(0.5)
                if self._giving_up or getattr(self.conn, "voice_activation_handler", None) is not self:
                    return
                now = time.monotonic()
                delta = now - last
                last = now
                if self._auth_polling or self._busy:
                    accumulated = 0.0
                    continue
                if self._playback_active() or getattr(self.conn, "client_is_speaking", False):
                    continue
                last_voice_ms = getattr(self.conn, "vad_last_voice_time", 0) or 0
                if last_voice_ms and time.time() * 1000 - last_voice_ms < 1000:
                    accumulated = 0.0
                    continue
                accumulated += delta
                if accumulated >= self._idle_limit_seconds():
                    await self.give_up_and_sleep()
                    return
        except asyncio.CancelledError:
            return

    async def give_up_and_sleep(self):
        """长时间没人说话时保留进度，再让设备休眠。"""
        await self._pause(_speech("common.idle_pause"))

    @classmethod
    def has_pending_custom_completion(cls, server, mac):
        draft = getattr(server, "_voice_onboarding_drafts", {}).get((mac, "skills"))
        return bool(
            draft
            and time.monotonic() - draft[0] < 1800
            and draft[1].get("state") == cls.CUSTOM_STEP
            and draft[1].get("_custom_before") == "completion"
        )

    def persist_configuration_progress(self):
        # 断线时保留已完成的自定义步骤。等待中的请求不能作为已完成记录。
        if not self._busy and not self._giving_up and (
            self.state == self.CUSTOM_STEP or self._custom_results
        ) and self.state != self.REBOOTING:
            self._save_draft()
        if self._idle_task is not None:
            self._idle_task.cancel()

    def _save_draft(self):
        server = getattr(self.conn, "server", None)
        mac = self._mac()
        if server is not None and mac:
            if not hasattr(server, "_voice_onboarding_drafts"):
                server._voice_onboarding_drafts = {}
            drafts = server._voice_onboarding_drafts
            fields = (
                "state", "nickname", "owner_title", "persona_name", "persona_templates",
                "persona_voices", "supplement_parts", "auth_queue", "auth_service", "auth_label",
                "auth_task_id", "auth_done", "auth_succeeded", "auth_failed", "auth_skipped",
                "include_auth", "rebind_auth", "ask_auth_consent", "_named_services",
                "_reboot_after_complete", "_reboot_after_general", "_completion_prefix",
                "_auth_status_after_code", "_profile_rebind", "_supplement_only",
                "_state_before_unbind", "_unbind_code",
                "_entered_skills", "_custom_before", "_custom_results",
                "announce_bind_success",
            )
            snapshot = {field: getattr(self, field) for field in fields}
            snapshot["_custom_results"] = self._custom_results.copy()
            if self.stage == "bind":
                # 内置绑定的手机号和验证码不进草稿，重新报号时仍可复用已确认称呼。
                before_number = self.state == self.CUSTOM_STEP and self._custom_before in {"greeting", "phone"}
                if self.state not in (self.GREET, self.CONFIRM_GREET) and not before_number:
                    snapshot["state"] = self.ASK_PHONE
                    snapshot["_custom_before"] = None
            key = (mac, self.stage)
            drafts.pop(key, None)
            drafts[key] = (time.monotonic(), snapshot)
            if len(drafts) > 256:
                drafts.pop(next(iter(drafts)))

    async def _pause(self, prompt):
        if self._giving_up:
            return
        self._giving_up = True
        self._save_draft()
        self.conn.close_after_chat = True
        self._invalidate_phone_wait()
        ready = self._asr_ready_task
        if ready is not None and not ready.done():
            ready.cancel()
        asr = getattr(self.conn, "asr", None)
        stop = getattr(asr, "disconnect", None)
        if stop is None:
            stop = getattr(asr, "stop_ws_connection", None)
        if stop is not None:
            stop()
        self.conn.logger.bind(tag=TAG).info("语音激活长时间无回应，断开ASR并让设备休眠")
        await self._say(prompt)

    async def _prompt_and_listen(self, text):
        """先播提示，等提示音快说完再连 ASR。不在整段提示音期间占着计费连接。"""
        if self._giving_up:
            return
        await self._say(text)
        self._schedule_asr_ready()

    def _schedule_asr_ready(self):
        task = self._asr_ready_task
        self._asr_ready_task = None
        if task is not None and not task.done():
            task.cancel()
        self._asr_ready_task = asyncio.create_task(self._connect_when_prompt_ending())

    async def _connect_when_prompt_ending(self):
        try:
            await self._wait_until_prompt_tail()
            if self._giving_up:
                return
            await self._connect_asr_before_prompt()
            while self._playback_active():
                await asyncio.sleep(0.05)
            asr = getattr(self.conn, "asr", None)
            finish = getattr(asr, "finish_prompt_guard", None)
            if finish is not None:
                finish()
        except asyncio.CancelledError:
            return

    async def _wait_until_prompt_tail(self):
        """等语音真正开始播放，并且服务端只剩大约 1 秒时再握手。

        设备端还有播放缓冲，这 1 秒够连上，又不会把整段提示音的时长算进识别费用。
        """
        saw_audio = False
        for _ in range(200):
            controller = getattr(self.conn, "audio_rate_controller", None)
            queued_ms = None
            if controller is not None and (len(controller.queue) > 0 or controller.play_position > 0):
                saw_audio = True
                queued_ms = len(controller.queue) * controller.interval_ms
            if saw_audio and not self._tts_still_generating() and queued_ms is not None and queued_ms <= 1000:
                return
            if saw_audio and not self._playback_active():
                return
            if not saw_audio and not self._playback_active() and not getattr(self.conn, "client_is_speaking", False):
                return
            await asyncio.sleep(0.05)

    def _tts_still_generating(self):
        tts = getattr(self.conn, "tts", None)
        if tts is None:
            return False
        return not tts.tts_text_queue.empty() or not tts.tts_audio_queue.empty()

    async def _connect_asr_before_prompt(self):
        timeout = _failover_timeout(self.conn, "ASR")
        while True:
            asr = getattr(self.conn, "asr", None)
            ensure = getattr(asr, "ensure_connected", None)
            if ensure is None:
                # 非流式 ASR 没有预连接环节，视为可用。
                return
            try:
                await asyncio.wait_for(ensure(self.conn), timeout=timeout)
                return
            except Exception as exc:
                _log_guide(
                    self.conn, "warning",
                    f"连接ASR失败({exc})，尝试切换备用provider",
                )
                marked = _mark_current_failed(self.conn, "ASR")
                if not await _swap_to_fallback(self.conn, "ASR", expect_active=marked):
                    return

    async def _say(self, text):
        from core.handle.sendAudioHandle import send_tts_message

        self.conn.sentence_id = uuid.uuid4().hex
        self.conn.client_abort = False
        try:
            await send_tts_message(self.conn, "start")
        except Exception as exc:
            self.conn.logger.bind(tag=TAG).warning(f"发送语音开始失败: {exc}")
        self.conn.client_is_speaking = True
        timeout = _failover_timeout(self.conn, "TTS")
        seen = set()
        while True:
            tts = getattr(self.conn, "tts", None)
            if tts is not None:
                seen.add(id(tts))
            probe = _TTSAudioProbe(tts) if tts is not None else None
            try:
                await asyncio.wait_for(
                    asyncio.to_thread(speak, self.conn, text), timeout=timeout
                )
                # 队列线程会吞掉合成异常，这里以“限定时间内是否产出音频”判活。
                # 线程中途换成另一个实例时，立刻在新实例上重播，不把这次等待再拉长。
                if probe is not None:
                    heard = await probe.wait_first_audio(timeout, self.conn)
                    if heard == "aborted":
                        return
                    if heard == "switched":
                        new_tts = getattr(self.conn, "tts", None)
                        if new_tts is None or id(new_tts) in seen:
                            raise TimeoutError("TTS 切换后仍未产出音频")
                        self.conn.client_abort = False
                        self.conn.sentence_id = uuid.uuid4().hex
                        self.conn.client_is_speaking = True
                        continue
                    if not heard:
                        raise TimeoutError("TTS 未在限定时间内产出音频")
                return
            except Exception as exc:
                if getattr(self.conn, "client_abort", False):
                    return
                _log_guide(
                    self.conn, "warning",
                    f"TTS服务失败({exc})，尝试切换备用provider",
                )
                marked = _mark_current_failed(self.conn, "TTS")
                if not await _swap_to_fallback(self.conn, "TTS", expect_active=marked):
                    break
                # 换一个 sentence_id 重播，避免和刚才半失败的队列内容冲突。
                # 清掉打断标记，否则新实例的文本线程会把重放整段丢掉。
                self.conn.client_abort = False
                self.conn.sentence_id = uuid.uuid4().hex
                self.conn.client_is_speaking = True
            finally:
                if probe is not None:
                    probe.restore(tts)
        failed_prompt_id = self.conn.sentence_id
        # 所有 provider 均失败：把文本推进字幕队列，避免流程彻底卡死。
        try:
            self.conn.tts.store_tts_text(self.conn.sentence_id, text)
            await asyncio.wait_for(send_tts_message(self.conn, "stop"), PLAYBACK_STOP_TIMEOUT_SECONDS)
        except Exception:
            await self._recover_stalled_playback(failed_prompt_id)
        finally:
            self.conn.client_is_speaking = False

    def _mac(self):
        return self.conn.headers.get("device-id")

    async def _post(self, path, payload):
        from config.manage_api_client import ManageApiClient

        if ManageApiClient._instance is None:
            raise Exception("API返回错误: 语音服务未连接管理后台")
        return await ManageApiClient._instance._execute_async_request(
            "POST", path, json=payload
        )
