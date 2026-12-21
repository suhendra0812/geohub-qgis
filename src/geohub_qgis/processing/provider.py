"""Processing provider *GeoHub*: clone a dataset, push edits, pull the latest.

Each algorithm checks its inputs in ``prepareAlgorithm`` and touches the
project in ``postProcessAlgorithm`` (both run on the main thread); the
network and GeoPackage work in ``processAlgorithm`` runs in the background
like the plugin's own tasks, so a batch run or a model does not freeze QGIS.
"""

from __future__ import annotations

from qgis.core import (
    Qgis,
    QgsProcessingAlgorithm,
    QgsProcessingException,
    QgsProcessingOutputFile,
    QgsProcessingOutputNumber,
    QgsProcessingOutputString,
    QgsProcessingParameterBoolean,
    QgsProcessingParameterEnum,
    QgsProcessingParameterFolderDestination,
    QgsProcessingParameterString,
    QgsProcessingParameterVectorLayer,
    QgsProcessingProvider,
    QgsProject,
)

from ..edit.sync import SyncError, add_new_layers, client_for_clone, pull_clone, push_clone, reload_clone_layers
from ..network import make_client
from ..offline.clone import CloneCanceled, add_clone_to_project, clone_dataset, default_clone_folder, layer_clone_path
from ..settings import Connection, load_connections

GROUP = "geohub"
GROUP_NAME = "GeoHub"


def _signed_in() -> list[Connection]:
    return [c for c in load_connections() if c.authcfg]


class _Algorithm(QgsProcessingAlgorithm):
    """Common naming; subclasses set ``ID``, ``TITLE`` and ``HELP``."""

    ID = ""
    TITLE = ""
    HELP = ""

    def name(self) -> str:
        return self.ID

    def displayName(self) -> str:  # noqa: N802 - QGIS API
        return self.TITLE

    def group(self) -> str:
        return GROUP_NAME

    def groupId(self) -> str:  # noqa: N802 - QGIS API
        return GROUP

    def shortHelpString(self) -> str:  # noqa: N802 - QGIS API
        return self.HELP

    def createInstance(self):  # noqa: N802 - QGIS API
        return type(self)()


class CloneDatasetAlgorithm(_Algorithm):
    ID = "clone_dataset"
    TITLE = "Clone dataset GeoHub ke GeoPackage"
    HELP = (
        "Mengunduh seluruh data yang boleh Anda baca dari satu dataset GeoHub ke GeoPackage baru untuk disunting "
        "luring. ID dataset ada di alamat halaman dataset di portal (/catalogue/item/<id>) atau di Properti."
    )

    CONNECTION, DATASET, FOLDER, ADD = "CONNECTION", "DATASET", "FOLDER", "ADD_TO_PROJECT"
    OUTPUT, ASSET = "OUTPUT", "ASSET_ID"

    def initAlgorithm(self, config=None):  # noqa: N802 - QGIS API
        names = [c.name for c in _signed_in()] or ["(belum ada koneksi yang masuk)"]
        self.addParameter(QgsProcessingParameterEnum(self.CONNECTION, "Koneksi GeoHub", options=names, defaultValue=0))
        self.addParameter(QgsProcessingParameterString(self.DATASET, "ID dataset"))
        self.addParameter(QgsProcessingParameterFolderDestination(self.FOLDER, "Folder tujuan", defaultValue=default_clone_folder()))
        self.addParameter(QgsProcessingParameterBoolean(self.ADD, "Tambahkan ke proyek", defaultValue=True))
        self.addOutput(QgsProcessingOutputFile(self.OUTPUT, "GeoPackage clone"))
        self.addOutput(QgsProcessingOutputString(self.ASSET, "ID dataset"))

    def prepareAlgorithm(self, parameters, context, feedback):  # noqa: N802 - QGIS API
        connections = _signed_in()
        if not connections:
            raise QgsProcessingException("Belum ada koneksi GeoHub yang masuk. Pakai GeoHub > Hubungkan… dulu.")
        index = self.parameterAsEnum(parameters, self.CONNECTION, context)
        self._connection = connections[min(max(index, 0), len(connections) - 1)]
        self._asset_id = self.parameterAsString(parameters, self.DATASET, context).strip()
        if not self._asset_id:
            raise QgsProcessingException("ID dataset wajib diisi.")
        self._folder = self.parameterAsString(parameters, self.FOLDER, context)
        self._add = self.parameterAsBoolean(parameters, self.ADD, context)
        self._path = ""
        return True

    def processAlgorithm(self, parameters, context, feedback):  # noqa: N802 - QGIS API
        client = make_client(self._connection.base_url, self._connection.authcfg)
        try:
            info = clone_dataset(client, self._connection, self._asset_id, self._folder, feedback)
        except CloneCanceled:
            return {}
        except Exception as exc:  # noqa: BLE001 - reported as an algorithm failure
            raise QgsProcessingException(f"Clone gagal: {exc}") from exc
        self._path = info.path
        feedback.pushInfo(f"Clone selesai: {info.path} ({', '.join(info.layers.values())}).")
        if info.skipped:
            feedback.pushWarning(f"{info.skipped} fitur GeometryCollection tidak ikut di-clone.")
        return {self.OUTPUT: info.path, self.ASSET: info.asset_id}

    def postProcessAlgorithm(self, context, feedback):  # noqa: N802 - QGIS API
        if self._add and self._path:
            add_clone_to_project(self._path, context.project() or QgsProject.instance())
        return {}


class _CloneLayerAlgorithm(_Algorithm):
    """Algorithms that act on a clone layer of the project."""

    CLONE = "CLONE"

    def _add_clone_parameter(self) -> None:
        self.addParameter(
            QgsProcessingParameterVectorLayer(self.CLONE, "Layer clone GeoHub", [Qgis.ProcessingSourceType.Vector])
        )

    def _resolve(self, parameters, context) -> None:
        layer = self.parameterAsVectorLayer(parameters, self.CLONE, context)
        path = layer_clone_path(layer) if layer is not None else None
        if not path:
            raise QgsProcessingException("Pilih salah satu layer clone GeoHub (dibuat dengan Clone untuk edit…).")
        if layer.isEditable() and layer.isModified():
            raise QgsProcessingException("Layer punya edit yang belum disimpan; simpan atau batalkan edit dulu.")
        try:
            self._client = client_for_clone(path)
        except (SyncError, ValueError) as exc:
            raise QgsProcessingException(str(exc)) from exc
        self._path = path


class PushEditsAlgorithm(_CloneLayerAlgorithm):
    ID = "push_edits"
    TITLE = "Kirim edit ke GeoHub"
    HELP = (
        "Mengirim edit tertunda dari satu clone ke GeoHub. Fitur yang konflik tetap tertunda dan dicatat; "
        "selesaikan lewat GeoHub > Konflik…."
    )
    ACCEPTED, CONFLICTS, REJECTED = "ACCEPTED", "CONFLICTS", "REJECTED"

    def initAlgorithm(self, config=None):  # noqa: N802 - QGIS API
        self._add_clone_parameter()
        self.addOutput(QgsProcessingOutputNumber(self.ACCEPTED, "Diterima"))
        self.addOutput(QgsProcessingOutputNumber(self.CONFLICTS, "Konflik"))
        self.addOutput(QgsProcessingOutputNumber(self.REJECTED, "Ditolak"))

    def prepareAlgorithm(self, parameters, context, feedback):  # noqa: N802 - QGIS API
        self._resolve(parameters, context)
        return True

    def processAlgorithm(self, parameters, context, feedback):  # noqa: N802 - QGIS API
        try:
            result = push_clone(self._path, self._client, feedback)
        except Exception as exc:  # noqa: BLE001 - reported as an algorithm failure
            raise QgsProcessingException(f"Kirim edit gagal: {exc}") from exc
        feedback.pushInfo(f"{len(result.accepted)} diterima, {len(result.conflicts)} konflik, {len(result.rejected)} ditolak.")
        if result.error:
            feedback.reportError(f"Pengiriman berhenti: {result.error}. Edit yang belum terkirim tetap tertunda.")
        if result.conflicts:
            feedback.pushWarning("Ada konflik; selesaikan lewat GeoHub > Konflik….")
        for gid, status, message in result.rejected:
            feedback.pushWarning(f"{gid}: {status} {message}")
        return {
            self.ACCEPTED: len(result.accepted),
            self.CONFLICTS: len(result.conflicts),
            self.REJECTED: len(result.rejected),
        }

    def postProcessAlgorithm(self, context, feedback):  # noqa: N802 - QGIS API
        reload_clone_layers(self._path)
        return {}


class PullLatestAlgorithm(_CloneLayerAlgorithm):
    ID = "pull_latest"
    TITLE = "Ambil data terbaru dari GeoHub"
    HELP = (
        "Menggabungkan perubahan server ke satu clone tanpa menyentuh edit tertunda. Jangan menyunting layer "
        "clone selama proses berjalan."
    )
    UPDATED, DELETED, CONFLICTS = "UPDATED", "DELETED", "CONFLICTS"

    def initAlgorithm(self, config=None):  # noqa: N802 - QGIS API
        self._add_clone_parameter()
        self.addOutput(QgsProcessingOutputNumber(self.UPDATED, "Diperbarui"))
        self.addOutput(QgsProcessingOutputNumber(self.DELETED, "Dihapus"))
        self.addOutput(QgsProcessingOutputNumber(self.CONFLICTS, "Konflik"))

    def prepareAlgorithm(self, parameters, context, feedback):  # noqa: N802 - QGIS API
        self._resolve(parameters, context)
        self._new_layers: list[str] = []
        return True

    def processAlgorithm(self, parameters, context, feedback):  # noqa: N802 - QGIS API
        try:
            result = pull_clone(self._path, self._client, feedback)
        except CloneCanceled:
            return {}
        except Exception as exc:  # noqa: BLE001 - reported as an algorithm failure
            raise QgsProcessingException(f"Ambil terbaru gagal: {exc}") from exc
        self._new_layers = result.new_layers
        feedback.pushInfo(f"{len(result.upsert)} diperbarui, {len(result.delete)} dihapus, {len(result.conflicts)} konflik.")
        if result.conflicts:
            feedback.pushWarning("Ada konflik; selesaikan lewat GeoHub > Konflik….")
        return {
            self.UPDATED: len(result.upsert),
            self.DELETED: len(result.delete),
            self.CONFLICTS: len(result.conflicts),
        }

    def postProcessAlgorithm(self, context, feedback):  # noqa: N802 - QGIS API
        kept = reload_clone_layers(self._path)
        add_new_layers(self._path, self._new_layers)
        if kept:
            feedback.pushWarning(f"Layer {', '.join(kept)} masih punya edit belum disimpan dan tidak dimuat ulang.")
        return {}


class GeoHubProcessingProvider(QgsProcessingProvider):
    def id(self) -> str:
        return GROUP

    def name(self) -> str:
        return GROUP_NAME

    def longName(self) -> str:  # noqa: N802 - QGIS API
        return "GeoHub"

    def loadAlgorithms(self):  # noqa: N802 - QGIS API
        for algorithm in (CloneDatasetAlgorithm, PushEditsAlgorithm, PullLatestAlgorithm):
            self.addAlgorithm(algorithm())
