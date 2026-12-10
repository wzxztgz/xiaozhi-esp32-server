"""RAGFlow 检索：多个知识库嵌入模型不一致时按库分别查，再合并结果。"""
import json
from types import SimpleNamespace

import httpx
import pytest

from plugins_func.functions import search_from_ragflow as rag
from plugins_func.register import Action


def _conn(dataset_ids):
    return SimpleNamespace(
        config={
            "plugins": {
                "search_from_ragflow": {
                    "base_url": "http://ragflow",
                    "api_key": "ragflow-key",
                    "dataset_ids": dataset_ids,
                    "top_k": 8,
                }
            }
        }
    )


def _patch_client(monkeypatch, handler):
    class FakeClient:
        def __init__(self, *args, **kwargs):
            pass

        async def __aenter__(self):
            return self

        async def __aexit__(self, exc_type, exc, tb):
            return False

        async def post(self, url, json=None, headers=None):
            request = httpx.Request("POST", url, json=json, headers=headers)
            response = handler(request)
            response.request = request
            return response

    monkeypatch.setattr(rag.httpx, "AsyncClient", FakeClient)


def _ok(content, similarity=0.5):
    return {
        "code": 0,
        "data": {"chunks": [{"content": content, "similarity": similarity}]},
    }


@pytest.mark.asyncio
async def test_mixed_embedding_models_are_searched_per_dataset(monkeypatch):
    calls = []

    def handler(request: httpx.Request) -> httpx.Response:
        body = json.loads(request.content.decode())
        calls.append(body["dataset_ids"])
        assert body["question"] == "XAtom 能控灯吗"
        assert body["top_k"] == 8
        if body["dataset_ids"] == ["ds-a", "ds-b"]:
            return httpx.Response(
                200,
                json={
                    "code": 102,
                    "message": 'Datasets use different embedding models."',
                },
            )
        if body["dataset_ids"] == ["ds-a"]:
            return httpx.Response(
                200,
                json={
                    "code": 0,
                    "data": {
                        "chunks": [
                            {"content": "甲库第一条", "similarity": 0.2},
                            {"content": "甲库第二条", "similarity": 0.9},
                        ]
                    },
                },
            )
        if body["dataset_ids"] == ["ds-b"]:
            return httpx.Response(
                200,
                json={
                    "code": 0,
                    "data": {"chunks": [{"content": "乙库第一条", "similarity": 0.99}]},
                },
            )
        return httpx.Response(200, json={"code": 500, "message": "unexpected"})

    _patch_client(monkeypatch, handler)
    result = await rag.search_from_ragflow(_conn(["ds-a", "ds-b"]), "XAtom 能控灯吗")

    assert calls[0] == ["ds-a", "ds-b"]
    assert ["ds-a"] in calls
    assert ["ds-b"] in calls
    assert result.action == Action.REQLLM
    text = result.result
    assert text.index("甲库第一条") < text.index("乙库第一条") < text.index("甲库第二条")


@pytest.mark.asyncio
async def test_matching_embedding_models_stay_one_request(monkeypatch):
    calls = []

    def handler(request: httpx.Request) -> httpx.Response:
        body = json.loads(request.content.decode())
        calls.append(body["dataset_ids"])
        return httpx.Response(200, json=_ok("同一模型的结果"))

    _patch_client(monkeypatch, handler)
    result = await rag.search_from_ragflow(_conn(["ds-a", "ds-b"]), "问题")

    assert calls == [["ds-a", "ds-b"]]
    assert result.action == Action.REQLLM
    assert "同一模型的结果" in result.result


@pytest.mark.asyncio
async def test_other_api_error_keeps_the_ragflow_message(monkeypatch):
    def handler(request: httpx.Request) -> httpx.Response:
        return httpx.Response(200, json={"code": 102, "message": "知识库不存在"})

    _patch_client(monkeypatch, handler)
    result = await rag.search_from_ragflow(_conn(["ds-a", "ds-b"]), "问题")

    assert result.action == Action.RESPONSE
    assert result.response == "RAG接口返回异常（错误码：102）：知识库不存在"


@pytest.mark.asyncio
async def test_per_dataset_failure_still_uses_the_successful_library(monkeypatch):
    def handler(request: httpx.Request) -> httpx.Response:
        body = json.loads(request.content.decode())
        if len(body["dataset_ids"]) > 1:
            return httpx.Response(
                200,
                json={"code": 102, "message": "Datasets use different embedding models."},
            )
        if body["dataset_ids"] == ["ds-b"]:
            return httpx.Response(200, json={"code": 102, "message": "知识库不存在"})
        return httpx.Response(200, json=_ok("只有甲库可用"))

    _patch_client(monkeypatch, handler)
    result = await rag.search_from_ragflow(_conn(["ds-a", "ds-b"]), "问题")

    assert result.action == Action.REQLLM
    assert "只有甲库可用" in result.result
