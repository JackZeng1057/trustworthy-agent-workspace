"""What attached files add to a task's first request (agent.md 5.12).

Each text file is saved whole as an Artifact and shown up to a budget inside
`<untrusted>`; when any is cut, `read_artifact` joins the tools so the rest is
one call away. Images ride as references on the request message and are turned
into data URLs only when a request is sent, so checkpoints stay small.
"""

from __future__ import annotations

from dataclasses import dataclass, field

from taw_py.domain.attachments import (
    INLINE_CHARS_EACH,
    INLINE_CHARS_TOTAL,
    Attachment,
    decode_text,
)
from taw_py.domain.contract import TaskContract
from taw_py.domain.messages import Message
from taw_py.harness.policy import fence
from taw_py.harness.state import RunDeps


@dataclass(frozen=True)
class Attached:
    text: str = ""
    images: list[str] = field(default_factory=list)
    needs_reader: bool = False


def attached(contract: TaskContract, deps: RunDeps, task_id: str) -> Attached:
    if not contract.attachments or deps.attachments is None:
        return Attached()
    blocks, images, cut, room = [], [], False, INLINE_CHARS_TOTAL
    for item in contract.attachments:
        if item.kind == "image":
            images.append(item.sha256)
            blocks.append(f"[attached image {item.name}: shown below]")
            continue
        text = decode_text(deps.attachments.read(item.sha256), item.name)
        shown = text[: min(INLINE_CHARS_EACH, max(room, 0))]
        room -= len(shown)
        note = f"[attached file {item.name}, {len(text)} chars"
        if len(shown) < len(text):
            artifact = deps.store.save_artifact(task_id, text, media_type=item.media_type,
                                                role="attachment")  # fmt: skip
            note += f"; first {len(shown)} shown, read_artifact {artifact.id} for the rest"
            cut = True
        blocks.append(f"{note}]\n<untrusted>\n{fence(shown)}\n</untrusted>")
    return Attached("\n\n".join(blocks), images, cut)


def with_images(message: Message, deps: RunDeps, contract: TaskContract) -> Message:
    """The message as sent: image references become data URLs."""
    refs = message.get("images")
    if not refs or deps.attachments is None:
        return message
    by_sha = {a.sha256: a for a in contract.attachments}
    urls = [deps.attachments.data_url(by_sha[ref]) for ref in refs if ref in by_sha]
    return {**message, "image_urls": urls}


def describe(attachments: tuple[Attachment, ...]) -> list[dict[str, object]]:
    return [a.model_dump(include={"name", "kind", "size"}) for a in attachments]
