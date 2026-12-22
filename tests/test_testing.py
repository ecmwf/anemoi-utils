# (C) Copyright 2026- Anemoi contributors.
#
# This software is licensed under the terms of the Apache Licence Version 2.0
# which can be obtained at http://www.apache.org/licenses/LICENSE-2.0.
#
# In applying this licence, ECMWF does not waive the privileges and immunities
# granted to it by virtue of its status as an intergovernmental organisation
# nor does it submit to any jurisdiction.

import shutil
from pathlib import Path

import pytest

from anemoi.utils.testing import GetTestArchive, TemporaryDirectoryForTestData


class FakeGetTestData:
    """Stand-in for GetTestData: builds a .zip locally instead of downloading it."""

    def __init__(self, directory: TemporaryDirectoryForTestData, source: Path) -> None:
        self.directory = directory
        self.source = source
        self.calls: list[str] = []

    def __call__(self, path: str) -> str:
        self.calls.append(path)
        target = Path(self.directory(path))
        target.parent.mkdir(parents=True, exist_ok=True)
        content = self.source / path
        content.mkdir(parents=True, exist_ok=True)
        (content / "data.txt").write_text(path)
        archive = shutil.make_archive(str(target.with_suffix("")), "zip", content)
        return archive


@pytest.fixture
def get_test_archive(tmp_path: Path) -> GetTestArchive:
    directory = TemporaryDirectoryForTestData(tmp_path / "cache")
    return GetTestArchive(directory, FakeGetTestData(directory, tmp_path / "source"))


def test_get_test_archive_single(get_test_archive: GetTestArchive) -> None:
    result = get_test_archive("a/one.zip")

    assert isinstance(result, Path)
    assert (result / "data.txt").read_text() == "a/one.zip"


def test_get_test_archive_list(get_test_archive: GetTestArchive) -> None:
    paths = ["a/one.zip", "b/two.zip"]

    result = get_test_archive(paths)

    assert isinstance(result, list)
    assert [(r / "data.txt").read_text() for r in result] == paths


@pytest.mark.parametrize("path", [("a/one.zip",), iter(["a/one.zip"]), Path("a/one.zip")])
def test_get_test_archive_rejects_other_types(get_test_archive: GetTestArchive, path) -> None:
    with pytest.raises(TypeError, match="path must be a str or list"):
        get_test_archive(path)


def test_get_test_archive_list_uses_cache(get_test_archive: GetTestArchive) -> None:
    first = get_test_archive("a/one.zip")
    result = get_test_archive(["a/one.zip", "b/two.zip"])

    assert result[0] == first
    assert get_test_archive.get_test_data.calls == ["a/one.zip", "b/two.zip"]
