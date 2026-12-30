"""Tests for utils/xml_records.py: reading records from intact and broken files."""

import xml.etree.ElementTree as ET

import pytest

from utils import xml_records
from utils.xml_records import read_records, remove_forbidden_characters


def record(number, name="Anlage"):
    return f"<Unit><Id>SEE{number}</Id><Name>{name}</Name></Unit>"


def document(*records):
    return "<?xml version='1.0' encoding='UTF-16'?>\r\n<Units>\r\n  " + "\r\n  ".join(records) + "\r\n</Units>"


def read(tmp_path, xml, encoding="utf-16"):
    """Returns the names by ID, the repaired and the skipped records."""
    file = tmp_path / "Units.xml"
    file.write_bytes(xml.encode(encoding, "surrogatepass"))
    repaired, skipped = [], []
    records = read_records(
        file,
        "Unit",
        "Id",
        lambda record_id, removed: repaired.append((record_id, removed)),
        lambda record_id, error: skipped.append((record_id, type(error))),
    )
    names = {element.findtext("Id"): element.findtext("Name") for element in records}
    return names, repaired, skipped


class TestRemoveForbiddenCharacters:
    @pytest.mark.parametrize(
        "text, cleaned, removed",
        [
            ("ZS&#x02;SM2", "ZSSM2", ["U+0002"]),
            ("a&#31;b&#x0;c", "abc", ["U+001F", "U+0000"]),
            ("a\x02b\uffffc", "abc", ["U+0002", "U+FFFF"]),
            ("a&#xD83D;b&#x110000;c", "abc", ["U+D83D", "U+110000"]),
            # allowed: tab, line breaks, other references and escaped text
            ("a&#x0D;&#10;&#9;&#xE4;&#x1F600;", "a&#x0D;&#10;&#9;&#xE4;&#x1F600;", []),
            ("a&amp;#x02;b \t\r\n ä€😀", "a&amp;#x02;b \t\r\n ä€😀", []),
        ],
    )
    def test_only_forbidden_characters_are_removed(self, text, cleaned, removed):
        assert remove_forbidden_characters(text) == (cleaned, removed)


class TestReadRecords:
    @pytest.mark.parametrize("encoding", ["utf-16", "utf-8", "utf-8-sig"])
    def test_encodings(self, tmp_path, encoding):
        names, repaired, skipped = read(tmp_path, document(record(1, "Süd 😀 &amp; Co"), record(2)), encoding)
        assert names == {"SEE1": "Süd 😀 & Co", "SEE2": "Anlage"}
        assert repaired == skipped == []

    @pytest.mark.parametrize("block_size", [70, 97, 256, 1000])
    def test_result_does_not_depend_on_the_block_size(self, tmp_path, monkeypatch, block_size):
        """Records, end tags and surrogate pairs are cut at every position."""
        monkeypatch.setattr(xml_records, "BLOCK_SIZE", block_size)
        records = [record(i, "😀" * (i % 7) + "&#x02;" * (i % 5 == 0)) for i in range(100)]
        names, repaired, skipped = read(tmp_path, document(*records))
        assert names == {f"SEE{i}": "😀" * (i % 7) for i in range(100)}
        assert [record_id for record_id, _ in repaired] == [f"SEE{i}" for i in range(0, 100, 5)]
        assert skipped == []

    @pytest.mark.parametrize("name", ["a&#x02;b", "a\x02b", "a\ud83db"])
    def test_record_with_forbidden_character_is_kept(self, tmp_path, name):
        names, repaired, skipped = read(tmp_path, document(record(1), record(2, name), record(3)))
        assert names == {"SEE1": "Anlage", "SEE2": "ab", "SEE3": "Anlage"}
        assert [record_id for record_id, _ in repaired] == ["SEE2"]
        assert skipped == []

    @pytest.mark.parametrize("name", ["a & b", "a < b", "<b>", "&unknown;"])
    def test_malformed_record_is_skipped(self, tmp_path, name):
        names, repaired, skipped = read(tmp_path, document(record(1), record(2, name), record(3)))
        assert names == {"SEE1": "Anlage", "SEE3": "Anlage"}
        assert repaired == []
        assert skipped == [("SEE2", ET.ParseError)]

    @pytest.mark.parametrize("xml", ["<Units />", "<Units></Units>", document()])
    def test_empty_list(self, tmp_path, xml):
        assert read(tmp_path, xml) == ({}, [], [])

    @pytest.mark.parametrize("cut", [3, 12, 30])
    def test_truncated_file_raises(self, tmp_path, cut):
        with pytest.raises(ValueError, match="incomplete file"):
            read(tmp_path, document(record(1), record(2))[:-cut])

    def test_truncated_empty_list_raises(self, tmp_path):
        with pytest.raises(ET.ParseError):
            read(tmp_path, "<Units>")

    def test_large_file_without_expected_records_raises(self, tmp_path, monkeypatch):
        monkeypatch.setattr(xml_records, "BLOCK_SIZE", 50)
        with pytest.raises(ValueError, match="no <Unit> found"):
            read(tmp_path, document(record(1), record(2)).replace("Unit>", "Einheit>"))
