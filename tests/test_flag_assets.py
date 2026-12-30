"""Portable, synthetic coverage for the profile-local country flag converter."""

import io
from pathlib import Path
from unittest.mock import Mock

import pytest
from PIL import Image

from sp2_importer import flag_assets
from sp2_importer.discovery import SP2Installation


def _flag(pixel):
    image = Image.new("RGBA", (3, 2), (0, 0, 0, 0))
    image.putpixel((0, 0), pixel)
    data = io.BytesIO()
    image.save(data, format="TGA")
    return data.getvalue()


@pytest.fixture
def source(tmp_path, monkeypatch):
    mod = tmp_path / "mod"
    (mod / "data/textures/flags").mkdir(parents=True)
    (mod / "data/DATABASE.GDB").write_bytes(b"synthetic")
    installation = SP2Installation(tmp_path, mod, "test", "test", "1", "", True)

    def stage(_root, _database, directory):
        (directory / "COUNTRY.tsv").write_text(
            "ID\tFLAG\n21\tONE.tga\n7\tTWO.tga\n", encoding="utf-8-sig"
        )

    extractor = Mock(side_effect=stage)
    archive = Mock(return_value=_flag((255, 0, 0, 192)))
    monkeypatch.setattr(flag_assets, "extract_gdb_tables", extractor)
    monkeypatch.setattr(flag_assets, "extract_file_from_glm", archive)
    return installation, extractor, archive


def _pixels(directory: Path, cid: int | str):
    with Image.open(directory / f"{cid}.png") as image:
        assert image.mode == "RGBA"
        return image.getpixel((0, 0)), image.getpixel((0, 1))


def test_numeric_mapping_loose_override_and_generation_isolation(tmp_path, source):
    install, extractor, archive = source
    root = tmp_path / "profile"
    loose = install.mod_dir / "data/textures/flags/TWO.tga"
    loose.write_bytes(_flag((0, 255, 0, 128)))
    flags = flag_assets.build_flag_assets(root, install)
    assert flags.is_relative_to(root)
    assert {p.name for p in flags.iterdir()} == {"7.png", "21.png"}
    archive.assert_called_once_with(
        install.mod_dir / "sp2.glm", "./data/textures/flags/", "ONE.tga"
    )
    assert _pixels(flags, 7) == ((0, 255, 0, 128), (0, 0, 0, 0))
    assert _pixels(flags, 21) == ((255, 0, 0, 192), (0, 0, 0, 0))
    assert flags == flag_assets.build_flag_assets(root, install)
    loose.write_bytes(_flag((0, 0, 255, 255)))
    updated = flag_assets.build_flag_assets(root, install)
    assert updated != flags
    assert _pixels(flags, 7)[0] == (0, 255, 0, 128)
    assert _pixels(updated, 7)[0] == (0, 0, 255, 255)
    extractor.assert_called_once()
    assert updated != flag_assets.build_flag_assets(tmp_path / "other", install)


def test_missing_asset_does_not_publish_incomplete_generation(tmp_path, source):
    install, _, archive = source
    archive.return_value = None
    root = tmp_path / "profile"
    with pytest.raises(FileNotFoundError, match="TWO.tga"):
        flag_assets.build_flag_assets(root, install)
    assert not list(root.rglob("*.png"))


def test_reject_nonlocal_filenames(tmp_path, source):
    install, extractor, archive = source

    def stage(_root, _database, directory):
        (directory / "COUNTRY.tsv").write_text(
            "ID\tFLAG\n2\t../other.tga\n", encoding="utf-8"
        )

    extractor.side_effect = stage
    with pytest.raises(ValueError, match="filename"):
        flag_assets.build_flag_assets(tmp_path / "profile", install)
    archive.assert_not_called()


def test_resource_art_requires_both_pictures_and_stays_in_profile(tmp_path, source):
    install, _, archive = source
    root = tmp_path / "profile"
    flags = flag_assets.build_flag_assets(root, install)
    pictures = flag_assets.build_flag_assets(root, install, include_market=True)
    assert pictures != flags and pictures.is_relative_to(root)
    assert _pixels(pictures, 7) == _pixels(flags, 7)
    for side, number in (("left", 724), ("right", 726)):
        archive.assert_any_call(
            install.mod_dir / "sp2.glm",
            "./images/window/misc/",
            f"resourcesstockmarket{side}.rc#{number:06d}.tga",
        )
        assert _pixels(pictures, f"market_{side}")[0] == (255, 0, 0, 192)
    archive.side_effect = lambda path, folder, name: (
        None if name.endswith("000726.tga") else _flag((255, 0, 0, 192))
    )
    assert flag_assets.build_flag_assets(root, install, include_market=True) == flags
    assert {p.name for p in flags.iterdir()} == {"7.png", "21.png"}
