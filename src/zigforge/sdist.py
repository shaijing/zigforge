"""Write deterministic source distributions."""

import gzip
import os
import tarfile
from io import BytesIO
from pathlib import Path
from tempfile import TemporaryDirectory

from .project import Project


def build_sdist(sdist_directory, config_settings=None):
    project = Project()
    filename = project.stem + ".tar.gz"
    output = Path(sdist_directory)
    output.mkdir(parents=True, exist_ok=True)
    epoch = int(os.environ.get("SOURCE_DATE_EPOCH", "0"))
    destination = output / filename
    files = list(project.source_files(exclude=destination.absolute()))
    with TemporaryDirectory(dir=output.resolve()) as tmp:
        staged = Path(tmp) / filename
        _write_sdist(project, files, staged, epoch)
        os.replace(staged, destination)
    return filename


def _write_sdist(project, files, staged, epoch):
    with (
        gzip.GzipFile(str(staged), "wb", mtime=epoch) as stream,
        tarfile.open(fileobj=stream, mode="w", format=tarfile.PAX_FORMAT) as archive,
    ):
        for path in files:
            info = archive.gettarinfo(str(path), project.stem + "/" + path.as_posix())
            info.uid = info.gid = 0
            info.uname = info.gname = ""
            info.mtime = epoch
            with path.open("rb") as source:
                archive.addfile(info, source)
        metadata = project.metadata.as_rfc822().as_bytes()
        info = tarfile.TarInfo(project.stem + "/PKG-INFO")
        info.size, info.mtime = len(metadata), epoch
        archive.addfile(info, BytesIO(metadata))
