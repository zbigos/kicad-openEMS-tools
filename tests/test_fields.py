"""Field recordings: cut per driver, the right way up, and placed where the file says."""
import numpy as np
import pytest

from helpers import small_config
from kicad_openems.results import fields
from kicad_openems.board import load as load_board
from kicad_openems.cli import main
from kicad_openems.config import load as load_config
from kicad_openems.simulate.jobs import jobs_of

h5py = pytest.importorskip("h5py")


def planned(tmp_path):
    config = load_config(small_config(tmp_path, old="ac_ground", new="fields: true\nac_ground"))
    board = load_board(config.board)
    job = jobs_of(config, board)[0]
    return job, job.model(config, board)


def write_dump(path, model, order="NXYZ"):
    """Two frames per driver. Driver i has the field i + 1 at the third x and the first y line, and -1 opposite."""
    with h5py.File(path, "w") as h:
        for k in range(6):
            data = np.zeros((3, len(model.grid.x), len(model.grid.y), 1), np.float32)
            data[2, 2, 0, 0], data[2, -1, -1, 0] = k // 2 + 1, -1
            item = h.create_dataset(f"FieldData/TD/{k:08d}", data=data)
            item.attrs["time"], item.attrs["d_order"] = [(k / 2 + 0.1) * 2.5e-9], order


def test_layers_are_recorded_between_copper_and_plane(tmp_path):
    _, model = planned(tmp_path)
    heights = model.field_heights()
    assert {layer: plane for layer, (_, plane) in heights.items()} == {"F.Cu": "In1.Cu", "B.Cu": "In2.Cu"}
    assert model.stackup.z["In1.Cu"] < heights["F.Cu"][0] < model.stackup.z["F.Cu"]
    assert model.stackup.z["B.Cu"] < heights["B.Cu"][0] < model.stackup.z["In2.Cu"]


def test_every_driver_gets_its_own_frames(tmp_path):
    job, model = planned(tmp_path)
    for layer in model.field_heights():
        write_dump(tmp_path / f"Ez_{layer}.h5", model)
    fields.split(job, model, tmp_path, ["A", "B", "C"])
    data = np.load(job.run_dir(job.drivers[1]) / "fields.npz")
    assert data["F.Cu"].shape == (2, len(model.grid.y), len(model.grid.x))
    assert data["F.Cu.time_ps"] == pytest.approx([250, 1500])
    frame = data["F.Cu"][1]
    assert frame.dtype == np.int8 and frame[0, 2] == 127 and frame[5, 5] == 0 and frame[-1, -1] == -64
    assert data["F.Cu.scale"] * 127 == pytest.approx(2)
    assert data["x_mm"][0] == pytest.approx(model.grid.x[0] - 0.05)
    assert data["F.Cu.z_mm"] == model.field_heights()["F.Cu"][0]


def test_coarser_frames_average_and_keep_their_place(tmp_path):
    job, model = planned(tmp_path)
    model.config.field_cells = 4
    for layer in model.field_heights():
        write_dump(tmp_path / f"Ez_{layer}.h5", model)
    fields.split(job, model, tmp_path, ["A", "B", "C"])
    data = np.load(job.run_dir(job.drivers[1]) / "fields.npz")
    rows, columns = data["F.Cu"].shape[1:]
    assert (rows, columns) == (len(model.grid.y) // 4, len(model.grid.x) // 4)
    assert data["F.Cu"][1, 0, 0] * data["F.Cu.scale"] == pytest.approx(2 / 16)
    assert np.diff(data["x_mm"])[0] == pytest.approx(columns * 0.4)


def test_field_cells_must_make_sense(tmp_path, capsys):
    assert main(["run", str(small_config(tmp_path)), "--field-cells", "0"]) == 2
    with pytest.raises(ValueError, match="more than"):
        fields.coarsen(np.zeros((1, 5, 5), np.float32), 6)


def test_unknown_axis_order_is_refused(tmp_path):
    _, model = planned(tmp_path)
    write_dump(tmp_path / "x.h5", model, order="KJI")
    with pytest.raises(ValueError, match="axis order"):
        fields.read_dump(tmp_path / "x.h5")


@pytest.mark.solver
def test_the_solver_writes_a_field_under_the_driven_trace(tmp_path):
    pytest.importorskip("openEMS")
    config = small_config(tmp_path, old="nets: [A, B, C]", new="nets: [A, B]")
    config.write_text("fields: true\n" + config.read_text())
    assert main(["run", str(config), "--archive", str(tmp_path / "zips")]) == 0
    data = np.load(tmp_path / "work/runs/traces/forward/A/fields.npz")
    frames = np.abs(data["F.Cu"].astype(int))
    row = frames.max(0)[:, frames.shape[2] // 2].argmax()
    y0, y1 = data["y_mm"]
    assert y0 + (row + 0.5) * (y1 - y0) / frames.shape[1] == pytest.approx(20.2, abs=0.11)     # trace A in the middle
