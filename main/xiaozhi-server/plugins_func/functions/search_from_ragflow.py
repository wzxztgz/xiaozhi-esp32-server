import asyncio
import json
import httpx
from config.logger import setup_logging
from plugins_func.register import register_function, ToolType, ActionResponse, Action
from typing import TYPE_CHECKING

if TYPE_CHECKING:
    from core.connection import ConnectionHandler

TAG = __name__
logger = setup_logging()

# RAGFlow 在一次检索里发现多个知识库的 embd_id 不同时返回这段文案，末尾多一个引号。
_MIXED_EMBEDDING_MODELS = "different embedding models"


def _error_detail(result):
    if not isinstance(result, dict):
        return "", "未知错误", ""
    error = result.get("error")
    detail = ""
    message = ""
    if isinstance(error, dict):
        detail = str(error.get("detail") or "")
        message = str(error.get("message") or "")
    top = result.get("message")
    top = str(top) if top else ""
    if not detail:
        detail = top or message or "未知错误"
    if not message:
        message = top
    return result.get("code", ""), detail, message


def _mixed_embedding_models(result):
    if not isinstance(result, dict) or result.get("code") in (0, "0", None):
        return False
    _, detail, message = _error_detail(result)
    return _MIXED_EMBEDDING_MODELS in f"{detail} {message}"


def _failure_response(result):
    error_code, error_detail, error_message = _error_detail(result)
    logger.bind(tag=TAG).error(
        f"RAGFlow API调用失败，响应码：{error_code}，错误详情：{error_detail}，完整响应：{result}"
    )
    error_response = f"RAG接口返回异常（错误码：{error_code}）"
    hint = error_message or error_detail
    if hint and hint != "未知错误":
        error_response += f"：{hint}"
    elif error_detail:
        error_response += f"\n详情：{error_detail}"
    return ActionResponse(Action.RESPONSE, None, error_response)


async def _post_retrieval(client, url, headers, payload):
    response = await client.post(url, json=payload, headers=headers)
    response.raise_for_status()
    response.encoding = "utf-8"
    return json.loads(response.text)


def _interleave_chunks(chunk_lists):
    merged = []
    index = 0
    while True:
        added = False
        for chunks in chunk_lists:
            if index < len(chunks):
                merged.append(chunks[index])
                added = True
        if not added:
            return merged
        index += 1


async def _retrieve_each_dataset(client, url, headers, payload, dataset_ids):
    unique_ids = list(dict.fromkeys(dataset_ids))

    async def one(dataset_id):
        single = dict(payload)
        single["dataset_ids"] = [dataset_id]
        return await _post_retrieval(client, url, headers, single)

    results = await asyncio.gather(
        *(one(dataset_id) for dataset_id in unique_ids),
        return_exceptions=True,
    )
    chunk_lists = []
    failures = 0
    for dataset_id, item in zip(unique_ids, results):
        if isinstance(item, Exception):
            failures += 1
            logger.bind(tag=TAG).error(
                f"按库检索失败，dataset_id={dataset_id}，详情：{item}"
            )
            continue
        if not isinstance(item, dict) or item.get("code") != 0:
            failures += 1
            logger.bind(tag=TAG).error(
                f"按库检索失败，dataset_id={dataset_id}，响应：{item}"
            )
            continue
        chunk_lists.append((item.get("data") or {}).get("chunks") or [])
    if failures == len(unique_ids):
        return None
    if len(chunk_lists) == 1:
        return chunk_lists[0]
    return _interleave_chunks(chunk_lists)


# 定义基础的函数描述模板
SEARCH_FROM_RAGFLOW_FUNCTION_DESC = {
    "type": "function",
    "function": {
        "name": "search_from_ragflow",
        "description": "从知识库中查询信息",
        "parameters": {
            "type": "object",
            "properties": {"question": {"type": "string", "description": "查询的问题"}},
            "required": ["question"],
        },
    },
}


@register_function(
    "search_from_ragflow", SEARCH_FROM_RAGFLOW_FUNCTION_DESC, ToolType.SYSTEM_CTL
)
async def search_from_ragflow(conn: "ConnectionHandler", question=None):
    # 确保字符串参数正确处理编码
    if question and isinstance(question, str):
        # 确保问题参数是UTF-8编码的字符串
        pass
    else:
        question = str(question) if question is not None else ""

    ragflow_config = conn.config.get("plugins", {}).get("search_from_ragflow", {})
    base_url = ragflow_config.get("base_url", "")
    api_key = ragflow_config.get("api_key", "")
    dataset_ids = ragflow_config.get("dataset_ids", [])

    url = base_url + "/api/v1/retrieval"
    headers = {"Authorization": f"Bearer {api_key}", "Content-Type": "application/json"}

    # 重排序模型使用 RAGFlow 上已配置的模型，不传 rerank_id。
    payload = {"question": question, "dataset_ids": dataset_ids}
    for key in ("similarity_threshold", "vector_similarity_weight", "top_k"):
        value = ragflow_config.get(key)
        if value is not None and value != "":
            payload[key] = value

    try:
        # 使用ensure_ascii=False确保JSON序列化时正确处理中文
        async with httpx.AsyncClient(timeout=httpx.Timeout(5.0, connect=3.0), verify=False) as client:
            result = await _post_retrieval(client, url, headers, payload)
            if _mixed_embedding_models(result) and len(dataset_ids) > 1:
                logger.bind(tag=TAG).warning(
                    f"知识库嵌入模型不一致，改为按库分别检索: {dataset_ids}"
                )
                chunks = await _retrieve_each_dataset(
                    client, url, headers, payload, dataset_ids
                )
                if chunks is None:
                    return _failure_response(result)
            elif result.get("code") != 0:
                return _failure_response(result)
            else:
                chunks = (result.get("data") or {}).get("chunks") or []

        contents = []
        for chunk in chunks:
            content = chunk.get("content", "")
            if content:
                # 安全地处理内容字符串
                if isinstance(content, str):
                    contents.append(content)
                elif isinstance(content, bytes):
                    contents.append(content.decode("utf-8", errors="replace"))
                else:
                    contents.append(str(content))

        if contents:
            # 组织知识库内容为引用模式
            context_text = f"# 关于问题【{question}】查到知识库如下\n"
            context_text += "```\n\n\n".join(contents[:5])
            context_text += "\n```"
        else:
            context_text = "根据知识库查询结果，没有相关信息。"
        return ActionResponse(Action.REQLLM, context_text, None)

    except httpx.TimeoutException as e:
        error_response = "RAG接口请求超时"
        error_response += "\n可能原因：RAGflow服务响应缓慢或网络延迟"
        error_response += "\n解决方案：请稍后重试或检查RAGflow服务性能"
        return ActionResponse(Action.RESPONSE, None, error_response)

    except httpx.HTTPStatusError as e:
        if hasattr(e.response, "status_code"):
            status_code = e.response.status_code
            error_response = f"RAG接口HTTP错误（状态码：{status_code}）"
            try:
                error_detail = e.response.json().get("error", {}).get("message", "")
                if error_detail:
                    error_response += f"\n错误详情：{error_detail}"
            except:
                pass
        else:
            error_response = f"RAG接口HTTP异常：{str(e)}"
        return ActionResponse(Action.RESPONSE, None, error_response)

    except httpx.HTTPError as e:
        error_response = "无法连接到RAG接口"
        error_response += "\n可能原因：RAGflow服务地址错误或服务未运行"
        error_response += "\n解决方案：请检查RAGflow服务地址配置和服务状态"
        return ActionResponse(Action.RESPONSE, None, error_response)

    except Exception as e:
        # 其他异常
        error_type = type(e).__name__
        logger.bind(tag=TAG).error(
            f"RAGflow处理异常，异常类型：{error_type}，详情：{str(e)}"
        )

        # 提供详细的错误信息
        error_response = f"RAG接口处理异常（{error_type}）：{str(e)}"
        return ActionResponse(Action.RESPONSE, None, error_response)
