"""Normalize gateways returning completion bodies on the Responses endpoint.

Requests keep the Responses route and payload. Native Responses pass through;
completion-shaped JSON/SSE is translated before the OpenAI SDK parses it.
"""

import codecs
import json
import re

import httpx

from deep_research.model_transport import IncompleteModelStream


def usage(value):
    if not isinstance(value, dict):
        return None
    from deep_research.usage_accounting import observe_usage
    observe_usage({"usage": value})
    incoming = value.get("prompt_tokens")
    outgoing = value.get("completion_tokens")
    if type(incoming) is not int or type(outgoing) is not int:
        return None
    return {"input_tokens": incoming, "output_tokens": outgoing,
        "total_tokens": value.get("total_tokens") or incoming + outgoing,
        "input_tokens_details": {"cached_tokens": (value.get("prompt_tokens_details") or {}).get("cached_tokens")},
        "output_tokens_details": {"reasoning_tokens": (value.get("completion_tokens_details") or {}).get("reasoning_tokens")}}


def envelope(value, output, status="completed"):
    return {"id": value.get("id") or "resp_compatible", "object": "response",
        "created_at": value.get("created") or 0, "model": value.get("model") or "",
        "status": status, "error": None, "incomplete_details": None,
        "output": output, "usage": usage(value.get("usage")),
        "parallel_tool_calls": True, "tools": [], "tool_choice": "auto"}


def message(identifier, text, status="completed"):
    return {"type": "message", "id": identifier, "role": "assistant", "status": status,
        "content": [{"type": "output_text", "text": text, "annotations": []}]}


def completion(value):
    choices = value.get("choices")
    if not isinstance(choices, list) or len(choices) != 1:
        raise ValueError("Responses gateway returned invalid choices")
    choice = choices[0]
    if choice.get("finish_reason") not in {"stop", "tool_calls"}:
        raise IncompleteModelStream("Responses gateway completion did not finish")
    item = choice.get("message") or {}
    if item.get("role") != "assistant":
        raise ValueError("Responses gateway returned an invalid message role")
    content = item.get("content")
    if content is not None and not isinstance(content, str):
        raise ValueError("Responses gateway returned an unsupported content shape")
    output = [message("msg_compatible", content)] if content else []
    for index, call in enumerate(item.get("tool_calls") or []):
        function = call["function"]
        output.append({"type": "function_call", "id": f"fc_compatible_{index}",
            "call_id": call["id"], "name": function["name"],
            "arguments": function["arguments"], "status": "completed"})
    return envelope(value, output)


class Events:
    def __init__(self):
        self.decoder = codecs.getincrementaldecoder("utf-8")()
        self.pending = ""
        self.chat = None
        self.base = {}
        self.output = []
        self.text = ""
        self.text_index = None
        self.tools = {}
        self.finished = None
        self.closed = False
        self.sequence = 0

    def emit(self, kind, **fields):
        event = {"type": kind, "sequence_number": self.sequence, **fields}
        self.sequence += 1
        return ("data: " + json.dumps(event, ensure_ascii=False) + "\n\n").encode()

    def close(self):
        if self.closed:
            return []
        if self.finished not in {"stop", "tool_calls"}:
            raise IncompleteModelStream("Responses gateway stream did not finish")
        if self.text_index is not None:
            self.output[self.text_index] = message("msg_compatible", self.text)
        for index in self.tools.values():
            self.output[index]["status"] = "completed"
        self.closed = True
        return [self.emit("response.completed", response=envelope(self.base, self.output))]

    def record(self, frame):
        data = "\n".join(line[5:].lstrip() for line in frame.splitlines() if line.startswith("data:"))
        if not data:
            return [(frame + "\n\n").encode()]
        if data == "[DONE]":
            return self.close() if self.chat else [(frame + "\n\n").encode()]
        value = json.loads(data)
        from deep_research.usage_accounting import observe_usage
        if isinstance(value, dict):
            observe_usage(value.get("response", value))
        if self.chat is None:
            self.chat = isinstance(value, dict) and "choices" in value
        if not self.chat:
            return [(frame + "\n\n").encode()]
        records = []
        if not self.base:
            self.base = {key: value.get(key) for key in ("id", "created", "model")}
            records.append(self.emit("response.created", response=envelope(self.base, [], "in_progress")))
        if value.get("usage"):
            self.base["usage"] = value["usage"]
        for choice in value.get("choices") or []:
            if choice.get("index", 0) != 0:
                raise ValueError("Responses gateway returned multiple streamed choices")
            delta = choice.get("delta") or {}
            if text := delta.get("content"):
                if self.text_index is None:
                    self.text_index = len(self.output)
                    self.output.append(message("msg_compatible", "", "in_progress"))
                    records.append(self.emit("response.output_item.added", output_index=self.text_index,
                        item=self.output[self.text_index].copy()))
                self.text += text
                records.append(self.emit("response.output_text.delta", item_id="msg_compatible",
                    output_index=self.text_index, content_index=0, delta=text, logprobs=[]))
            for call in delta.get("tool_calls") or []:
                key = call["index"]
                function = call.get("function") or {}
                if key not in self.tools:
                    index = len(self.output)
                    self.tools[key] = index
                    self.output.append({"type": "function_call", "id": f"fc_compatible_{key}",
                        "call_id": call["id"], "name": function["name"], "arguments": "", "status": "in_progress"})
                    records.append(self.emit("response.output_item.added", output_index=index,
                        item=self.output[index].copy()))
                index = self.tools[key]
                if arguments := function.get("arguments"):
                    self.output[index]["arguments"] += arguments
                    records.append(self.emit("response.function_call_arguments.delta", item_id=self.output[index]["id"],
                        output_index=index, delta=arguments))
            self.finished = choice.get("finish_reason") or self.finished
        return records

    def feed(self, chunk, final=False):
        self.pending += self.decoder.decode(chunk, final=final)
        records = []
        while match := re.search(r"\r?\n\r?\n", self.pending):
            frame, self.pending = self.pending[:match.start()], self.pending[match.end():]
            records.extend(self.record(frame))
        if final:
            if self.pending.strip():
                records.extend(self.record(self.pending))
                self.pending = ""
            if self.chat:
                records.extend(self.close())
        return records


class SyncStream(httpx.SyncByteStream):
    def __init__(self, response):
        self.response = response

    def __iter__(self):
        events = Events()
        for chunk in self.response.iter_bytes():
            yield from events.feed(chunk)
        yield from events.feed(b"", final=True)

    def close(self):
        self.response.close()


class AsyncStream(httpx.AsyncByteStream):
    def __init__(self, response):
        self.response = response

    async def __aiter__(self):
        events = Events()
        async for chunk in self.response.aiter_bytes():
            for record in events.feed(chunk):
                yield record
        for record in events.feed(b"", final=True):
            yield record

    async def aclose(self):
        await self.response.aclose()


def adapted(response, *, content=None, stream=None):
    headers = [(key, value) for key, value in response.headers.multi_items()
        if key.lower() not in {"content-length", "content-encoding"}]
    return httpx.Response(response.status_code, headers=headers, content=content, stream=stream,
        request=response.request, extensions=response.extensions)


def needs_adaptation(response):
    return response.is_success and response.request.url.path.rstrip("/").endswith("/responses")


class ResponsesClient(httpx.Client):
    def send(self, request, **kwargs):
        streaming = kwargs.pop("stream", False)
        result = super().send(request, stream=True, **kwargs)
        if needs_adaptation(result):
            if "text/event-stream" in result.headers.get("content-type", ""):
                result = adapted(result, stream=SyncStream(result))
            else:
                result.read()
                body = result.json()
                if isinstance(body, dict) and "choices" in body:
                    result = adapted(result, content=json.dumps(completion(body)).encode())
        if not streaming:
            result.read()
        return result


class AsyncResponsesClient(httpx.AsyncClient):
    async def send(self, request, **kwargs):
        streaming = kwargs.pop("stream", False)
        result = await super().send(request, stream=True, **kwargs)
        if needs_adaptation(result):
            if "text/event-stream" in result.headers.get("content-type", ""):
                result = adapted(result, stream=AsyncStream(result))
            else:
                await result.aread()
                body = result.json()
                if isinstance(body, dict) and "choices" in body:
                    result = adapted(result, content=json.dumps(completion(body)).encode())
        if not streaming:
            await result.aread()
        return result
