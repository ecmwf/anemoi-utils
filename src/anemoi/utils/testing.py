# (C) Copyright 2025- Anemoi contributors.
#
# This software is licensed under the terms of the Apache Licence Version 2.0
# which can be obtained at http://www.apache.org/licenses/LICENSE-2.0.
#
# In applying this licence, ECMWF does not waive the privileges and immunities
# granted to it by virtue of its status as an intergovernmental organisation
# nor does it submit to any jurisdiction.

import logging
import os
import shutil
import warnings
from collections.abc import Callable, Iterable
from functools import lru_cache
from pathlib import Path
from typing import overload

import pytest
from multiurl import download

from anemoi.utils.humanize import list_to_human

LOG = logging.getLogger(__name__)

TEST_DATA_URL = "https://object-store.os-api.cci1.ecmwf.int/ml-tests/test-data/samples/"


def _check_path(path: str) -> None:
    """Check if the given path is normalized, not absolute, and does not start with a dot.

    Parameters
    ----------
    path : str
        The path to check.

    Raises
    ------
    AssertionError
        If the path is not normalized, is absolute, or starts with a dot.
    """
    assert os.path.normpath(path) == path, f"Path '{path}' should be normalized"
    assert not os.path.isabs(path), f"Path '{path}' should not be absolute"
    assert not path.startswith("."), f"Path '{path}' should not start with '.'"


class TemporaryDirectoryForTestData:
    def __init__(self, base_dir: Path) -> None:
        self.base_dir = base_dir

    def __call__(self, path: str = "", archive: bool = False) -> str:
        if path == "":
            return str(self.base_dir)
        _check_path(path)
        return str(self.base_dir.joinpath(*Path(path).parts)) + (".extracted" if archive else "")


@pytest.fixture(scope="session")
def temporary_directory_for_test_data(tmp_path_factory: pytest.TempPathFactory) -> TemporaryDirectoryForTestData:
    base_dir = tmp_path_factory.mktemp("test_data_base")
    return TemporaryDirectoryForTestData(base_dir)


def url_for_test_data(path: str) -> str:
    """Generate the URL for the test data based on the given path.

    Parameters
    ----------
    path : str
        The relative path to the test data.

    Returns
    -------
    str
        The full URL to the test data.
    """
    _check_path(path)

    return f"{TEST_DATA_URL}{path}"


class GetTestData:
    def __init__(self, temporary_directory_for_test_data: TemporaryDirectoryForTestData) -> None:
        self.temporary_directory_for_test_data = temporary_directory_for_test_data

    def __call__(self, path: str, gzipped: bool = False) -> str:
        """Download the test data to a temporary directory and return the local path.
        Parameters
        ----------
        path : str
            The relative path to the test data.
        gzipped : bool, optional
            Flag indicating if the remote file is gzipped, by default False. The local file will be gunzipped.

        Returns
        -------
        str
            The local path to the downloaded test data.
        """

        if _offline():
            raise RuntimeError("Offline mode: cannot download test data, add @pytest.mark.skipif(not offline(),...)")

        target = self.temporary_directory_for_test_data(path)

        if os.path.exists(target):
            return target

        os.makedirs(os.path.dirname(target), exist_ok=True)
        url = url_for_test_data(path)

        if gzipped:
            url += ".gz"

        # Written to a .part file and renamed once complete: a broken download must not
        # leave a truncated `target`, which the next call would return as if it were whole.
        partial = target + ".part"

        LOG.info(f"Downloading test data from {url} to {target}")

        download(url, partial, maximum_retries=5, retry_after=60, timeout=60)

        if gzipped:
            import gzip

            gunzipped = target + ".gunzipped.part"
            with gzip.open(partial, "rb") as f_in:
                with open(gunzipped, "wb") as f_out:
                    shutil.copyfileobj(f_in, f_out)
            os.remove(partial)
            partial = gunzipped

        os.replace(partial, target)

        return target


@pytest.fixture()
def get_test_data(temporary_directory_for_test_data: TemporaryDirectoryForTestData) -> GetTestData:
    return GetTestData(temporary_directory_for_test_data)


class GetTestArchive:
    def __init__(
        self, temporary_directory_for_test_data: TemporaryDirectoryForTestData, get_test_data: GetTestData
    ) -> None:
        self.temporary_directory_for_test_data = temporary_directory_for_test_data
        self.get_test_data = get_test_data

    def __call__(self, path: str | list[str]) -> Path | list[Path]:
        """Download one or several archive files (.zip, .tar, .tar.gz, .tar.bz2, .tar.xz)
        to a temporary directory, unpack them, and return the local path(s) to the
        directory(ies) containing the extracted files.

        Parameters
        ----------
        path : str or list[str]
            The relative path to the test data, or an iterable (e.g. a list) of such paths.

        Returns
        -------
        Path or list[Path]
            The local path to the extracted test data if a single path is given,
            otherwise the list of local paths, in the same order as the input.
        Path or list[Path]
            The local path to the extracted test data if a single path is given,
            otherwise the list of local paths, in the same order as the input.
        """

        if isinstance(path, list):
            return [self(p) for p in path]
        elif not isinstance(path, str):
            raise TypeError("path must be a str or list[str]")

        target = Path(self.temporary_directory_for_test_data(path, archive=True))

        if os.path.exists(target):
            return target

        archive = self.get_test_data(path)

        shutil.unpack_archive(archive, os.path.dirname(target) + ".tmp")
        os.rename(os.path.dirname(target) + ".tmp", target)

        os.remove(archive)

        return target


@pytest.fixture()
def get_test_archive(
    temporary_directory_for_test_data: TemporaryDirectoryForTestData, get_test_data: GetTestData
) -> GetTestArchive:
    return GetTestArchive(temporary_directory_for_test_data, get_test_data)


def packages_installed(*names: str) -> bool:
    """Check if all the given packages are installed.

    Use this function to check if the required packages are installed before running tests.

    >>> @pytest.mark.skipif(not packages_installed("foo", "bar"), reason="Packages 'foo' and 'bar' are not installed")
    >>> def test_foo_bar() -> None:
    >>>    ...

    Parameters
    ----------
    names : str
        The names of the packages to check.

    Returns
    -------
    bool:
        Flag indicating if all the packages are installed."
    """

    warnings.warn(
        "The 'packages_installed' function is deprecated. Use '@skip_if_missing' instead.",
        DeprecationWarning,
        stacklevel=2,
    )

    for name in names:
        try:
            __import__(name)
        except ImportError:
            return False
    return True


def _missing_packages(*names: str) -> list[str]:
    """Check if the given packages are missing.

    Use this function to check if the required packages are missing before running tests.

    >>> @pytest.mark.skipif(missing_packages("foo", "bar"), reason="Packages 'foo' and 'bar' are not installed")
    >>> def test_foo_bar() -> None:
    >>>    ...

    Parameters
    ----------
    names : str
        The names of the packages to check.

    Returns
    -------
    list[str]:
        List of missing packages.
    """

    missing = []
    for name in names:
        try:
            __import__(name)
        except ImportError:
            missing.append(name)
    return missing


@lru_cache(maxsize=None)
def _offline() -> bool:
    """Check if we are offline."""
    from urllib import request
    from urllib.error import URLError

    # We consider ourselves online in CI environments, so that tests can run there
    # even if the website is not reachable. This ensure that we don't skip tests
    # unexpectedly in CI.

    IN_CI = (os.environ.get("GITHUB_WORKFLOW") is not None) or (os.environ.get("IN_CI_HPC") is not None)
    if IN_CI:
        return False

    try:
        request.urlopen("https://anemoi.ecmwf.int/status", timeout=10)
        return False
    except URLError:
        return True


skip_if_offline = pytest.mark.skipif(_offline(), reason="No internet connection")


def skip_missing_packages(*names: str) -> pytest.MarkDecorator:
    """Skip a test if any of the specified packages are missing.

    Parameters
    ----------
    names : str
        The names of the packages to check.

    Returns
    -------
    Callable
        A decorator that skips the test if any of the specified packages are missing.
    """

    missing = [f"'{p}'" for p in _missing_packages(*names)]

    reason = ""

    if len(missing) == 1:
        reason = f"Package {missing[0]} is not installed"
    elif len(missing):
        reason = f"Packages {list_to_human(missing)} are not installed"

    return pytest.mark.skipif(len(missing) > 0, reason=reason)


def skip_if_missing_command(cmd: str) -> pytest.MarkDecorator:
    """Skip a test if the specified command is not available.

    Parameters
    ----------
    cmd : str
        The name of the command to check.

    Returns
    -------
    Callable
        A decorator that skips the test if the specified command is not available.
    """

    import shutil

    return pytest.mark.skipif(not shutil.which(cmd), reason=f"Command '{cmd}' is not available")


def cli_testing(package: str, cmd: str, *args: str) -> None:
    """Run a CLI command for testing purposes.

    Parameters
    ----------
    package : str
        The name of the package containing the CLI commands.
        Can be 'anemoi-datasets' or 'anemoi.datasets'.
    cmd : str
        The command to run.
    *args : str
        Additional arguments to pass to the command.
    """

    package = package.replace("-", ".")
    COMMANDS = getattr(__import__(f"{package}.commands", fromlist=["COMMANDS"]), "COMMANDS")
    version = getattr(__import__(f"{package}._version", fromlist=["__version__"]), "__version__", "0.1.0")

    from anemoi.utils.cli import cli_main

    cli_main(
        version=version,
        description=f"Testing the '{cmd}' CLI command from the '{package}' package.",
        commands=COMMANDS,
        test_arguments=[cmd] + list(args),
    )


def run_tests(globals: dict[str, Callable[[], None]]) -> None:
    """Run all test functions that start with ``test_``.

    Parameters
    ----------
    globals : dict[str, Callable[[], None]]
        The global namespace containing the test functions.

    Example
    -------
    Call from a test file to run all tests in that file::

        if __name__ == "__main__":
            from anemoi.utils.testing import run_tests
            run_tests(globals())

    Useful for debugging or running tests in an interactive environment.

    """
    import logging

    import rich

    logging.basicConfig(level=logging.INFO)

    for name, obj in list(globals.items()):
        if name.startswith("test_") and callable(obj):
            pytestmark = getattr(obj, "pytestmark", None)
            if pytestmark is not None:
                if not isinstance(pytestmark, list):
                    pytestmark = [pytestmark]

                skip = False
                for m in pytestmark:
                    if m.name == "skipif" and m.args == (True,):
                        skip = True
                        rich.print(
                            f"[red]Skipping [bold]{name}[/bold] due to skipif condition [bold]{m.kwargs['reason']}[/bold].[/red]"
                        )
                        break
                if skip:
                    continue

            rich.print(f"[green]Running [bold]{name}[/bold]...[/green]")
            obj()
