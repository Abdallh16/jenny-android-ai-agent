"""Il salvataggio di un'immagine **si controlla**.

Tre giri di lavoro (kira10, kira11, kira12) sembravano giusti nel codice e sul
telefono non salvavano niente: nessuno guardava il file che doveva esistere.
Qui la regola e' quella che mancava — i byte devono essere un'immagine, e dopo
la scrittura il file deve esserci, non essere vuoto e avere un'intestazione vera.
"""

from __future__ import annotations

from jenny.agent.tools.image_save import SaveImageTool, _probe_image


def _png(width: int = 10, height: int = 20) -> bytes:
    header = b"\x00\x00\x00\rIHDR" + width.to_bytes(4, "big") + height.to_bytes(4, "big")
    return b"\x89PNG\r\n\x1a\n" + header + b"\x08\x06\x00\x00\x00"


def test_a_real_image_header_is_read_with_its_size() -> None:
    assert _probe_image(_png(1024, 768)) == "image/png 1024x768"


def test_junk_is_not_an_image() -> None:
    assert _probe_image(b"<!doctype html><html>not a picture</html>") is None
    assert _probe_image(b"") is None


def test_a_file_that_exists_and_is_not_empty_passes(tmp_path) -> None:
    (tmp_path / "downloads").mkdir()
    (tmp_path / "downloads" / "page-image.png").write_bytes(_png())
    tool = SaveImageTool(workspace=tmp_path)
    verdict = tool._verified("Saved downloads/page-image.png (33 bytes, image/png).", "image/png 10x20")
    assert "exists" in verdict
    assert "33 bytes" in verdict


def test_a_file_that_is_not_there_says_storage_refused(tmp_path) -> None:
    tool = SaveImageTool(workspace=tmp_path)
    verdict = tool._verified("Saved downloads/gone.png (12 bytes, image/png).", "image/png 10x20")
    assert verdict.startswith("Error:")
    assert "storage refused" in verdict
