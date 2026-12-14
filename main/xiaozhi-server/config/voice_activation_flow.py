import re
from dataclasses import dataclass
from functools import lru_cache

from jsonschema import Draft202012Validator
from referencing import Registry

from config.voice_activation import flow_settings


CHECKPOINTS = {
    "greeting", "phone", "sms", "nickname", "persona", "supplement",
    "skills", "authorization", "completion",
}
SKIP_DEFAULTS = {
    "greeting": False,
    "nickname": True,
    "persona": False,
    "supplement": True,
    "skills": True,
    "authorization": True,
}
STEP_ID = re.compile(r"[a-z][a-z0-9_]*")
ENDPOINT = re.compile(r"/[A-Za-z0-9_-]+(?:/[A-Za-z0-9_-]+)*")
REFERENCE = re.compile(r"\$\{([^{}]+)\}")


def _mapping(value, allowed, required):
    if not isinstance(value, dict) or set(value) - allowed or required - set(value):
        raise ValueError(f"需要字段 {sorted(required)}，允许字段 {sorted(allowed)}")
    return value


def _message(source, key):
    value = source.get(key)
    if not isinstance(value, str) or not value.strip():
        raise ValueError(f"{key} 必须是非空文本")
    return value


def _validator(schema):
    if not isinstance(schema, dict) or not schema:
        raise ValueError("必须提供非空 JSON Schema")
    Draft202012Validator.check_schema(schema)
    return Draft202012Validator(
        schema, registry=Registry(), format_checker=Draft202012Validator.FORMAT_CHECKER
    )


def _require_payload_schema(schema, name):
    shape = {"type", "const", "enum", "allOf", "anyOf", "oneOf", "$ref"}
    if not isinstance(schema, dict) or not shape.intersection(schema):
        raise ValueError(f"{name} 必须声明数据结构")
    if schema.get("type") == "object" and not {"properties", "additionalProperties"} <= schema.keys():
        raise ValueError(f"{name} 为对象时须声明 properties 和 additionalProperties")


def _render_request(value, context):
    if isinstance(value, dict):
        return {key: _render_request(item, context) for key, item in value.items()}
    if isinstance(value, list):
        return [_render_request(item, context) for item in value]
    ref = REFERENCE.fullmatch(value) if isinstance(value, str) else None
    if not ref:
        return value
    result = context
    for key in ref[1].split("."):
        result = result[key]
    return result


@dataclass(frozen=True)
class StepAPI:
    method: str
    path: str
    request: dict
    request_validator: Draft202012Validator
    response_validator: Draft202012Validator

    @classmethod
    def from_config(cls, config):
        fields = {"method", "path", "request", "request_schema", "response_schema"}
        _mapping(config, fields, fields)
        method = _message(config, "method")
        if method not in {"GET", "POST", "PUT", "PATCH", "DELETE"}:
            raise ValueError("method 必须是 GET、POST、PUT、PATCH 或 DELETE")
        path = _message(config, "path")
        if not ENDPOINT.fullmatch(path):
            raise ValueError("path 必须是管理后台的固定相对路径")
        request = _mapping(config["request"], {"query", "body"}, {"query", "body"})
        request_schema = config["request_schema"]
        validator = _validator(request_schema)
        if (
            request_schema.get("type") != "object"
            or set(request_schema.get("required", [])) != {"query", "body"}
            or set(request_schema.get("properties", {})) != {"query", "body"}
            or request_schema.get("additionalProperties") is not False
        ):
            raise ValueError("request_schema 必须完整声明且只允许 query 和 body")
        _require_payload_schema(request_schema["properties"]["query"], "request_schema.query")
        _require_payload_schema(request_schema["properties"]["body"], "request_schema.body")
        response_validator = _validator(config["response_schema"])
        _require_payload_schema(config["response_schema"], "response_schema")
        return cls(method, path, request, validator, response_validator)

    def arguments(self, context):
        request = _render_request(self.request, context)
        self.request_validator.validate(request)
        query, body = request["query"], request["body"]
        if not isinstance(query, dict):
            raise ValueError("query 必须是对象")
        for value in query.values():
            items = value if isinstance(value, list) else [value]
            if any(type(item) not in (str, int, float, bool) for item in items):
                raise ValueError("query 仅允许字符串、数字、布尔值或其数组")
        if self.method == "GET" and body is not None:
            raise ValueError("GET 请求的 body 必须为 null")
        arguments = {"params": query}
        if body is not None:
            arguments["json"] = body
        return arguments


@dataclass(frozen=True)
class ConfiguredStep:
    id: str
    before: str
    skippable: bool
    speech: dict
    instruction: str
    answer_validator: Draft202012Validator
    api: StepAPI | None

    @classmethod
    def from_config(cls, step_id, config):
        fields = {"before", "skippable", "speech", "prompts", "answer_schema", "api"}
        _mapping(config, fields, {"before", "speech", "prompts", "answer_schema"})
        before = _message(config, "before")
        if before not in CHECKPOINTS:
            raise ValueError(f"before 必须是 {sorted(CHECKPOINTS)} 之一")
        skippable = config.get("skippable", False)
        if type(skippable) is not bool:
            raise ValueError("skippable 必须是 true 或 false")
        speech = _mapping(
            config["speech"], {"ask", "retry", "api_failed", "done", "skipped"}, {"ask"}
        )
        for key in speech:
            _message(speech, key)
        prompts = _mapping(config["prompts"], {"answer"}, {"answer"})
        return cls(
            step_id, before, skippable, speech, _message(prompts, "answer"),
            _validator(config["answer_schema"]),
            StepAPI.from_config(config["api"]) if "api" in config else None,
        )


@lru_cache(maxsize=1)
def load_flow():
    flow = _mapping(flow_settings(), {"skippable", "custom_steps"}, set())
    skippable = _mapping(flow.get("skippable", {}), set(SKIP_DEFAULTS), set())
    if any(type(value) is not bool for value in skippable.values()):
        raise ValueError("voice_activation.yaml: flow.skippable 的值必须是 true 或 false")
    configured = flow.get("custom_steps", {})
    if not isinstance(configured, dict):
        raise ValueError("voice_activation.yaml: flow.custom_steps 必须是映射")
    steps = []
    for step_id, config in configured.items():
        if not isinstance(step_id, str) or not STEP_ID.fullmatch(step_id):
            raise ValueError("自定义步骤标识须由小写英文、数字或下划线组成，以字母开头")
        try:
            steps.append(ConfiguredStep.from_config(step_id, config))
        except Exception as exc:
            raise ValueError(f"voice_activation.yaml: flow.custom_steps.{step_id}: {exc}") from exc
    return {**SKIP_DEFAULTS, **skippable}, tuple(steps), skippable.get("skills") is True
