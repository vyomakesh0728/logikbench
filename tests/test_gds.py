import json
import os

from logikbench.gds import (
    check_signoff, inspect_gds, load_gds_config, write_trajectory,
)


def write_json(path, data):
    os.makedirs(os.path.dirname(path), exist_ok=True)
    with open(path, "w") as f:
        json.dump(data, f)


def make_signoff_tree(tmp_path, setup=20.0, hold=2.0, drcs=0):
    job = tmp_path / "job0"
    views = job / "write.views" / "0"
    route = job / "route.detailed" / "0"
    antenna = job / "route.antenna_repair" / "0"
    reports = views / "reports"
    reports.mkdir(parents=True)

    metrics = {
        "sc__metric__timing__setup__ws": setup,
        "sc__metric__timing__setup__tns": 0,
        "sc__metric__timing__hold__ws": hold,
        "sc__metric__timing__hold__tns": 0,
        "sc__metric__timing__fmax": 5.5e9,
        "sc__metric__timing__unconstrained": 0,
        "sc__metric__timing__clocks": 1,
        "sc__metric__timing__drv__max_slew": 0,
        "sc__metric__timing__drv__max_cap": 0,
        "sc__metric__timing__drv__max_fanout": 0,
        "sc__metric__timing__drv__floating__nets": 0,
        "sc__metric__timing__drv__floating__pins": 0,
        "sc__metric__timing__drv__overdriven__nets": 0,
        "sc__metric__timing__drv__overdriven__nets_parallel": 0,
    }
    write_json(reports / "metrics.json", metrics)
    write_json(
        route / "reports" / "metrics.json",
        {"sc__step__route__drc_errors": drcs},
    )
    write_json(
        antenna / "reports" / "metrics.json",
        {
            "sc__step__antenna__violating__nets": 0,
            "sc__step__antenna__violating__pins": 0,
        },
    )
    (reports / "floating_nets.rpt").write_text("")
    (reports / "overdriven_nets.rpt").write_text("")
    (views / "write.views.log").write_text(
        "All shapes on net VDD are connected.\n"
        "All shapes on net VSS are connected.\n"
    )
    outputs = views / "outputs"
    outputs.mkdir()
    (outputs / "test.sdc").write_text(
        "create_clock -name clk -period 200.0000\n"
    )
    for step in [
        "cleanup.clean",
        "floorplan.pin_placement",
        "place.global",
        "place.repair_design",
        "place.detailed",
        "cts.clock_tree_synthesis",
        "cts.repair_timing",
        "route.global",
    ]:
        write_json(job / step / "0" / "reports" / "metrics.json", metrics)
    return job


def test_gds_config_has_measured_chip_fixes():
    arbiter = load_gds_config("basic", "arbiter")
    bin2gray = load_gds_config("basic", "bin2gray")

    assert arbiter["clock_ns"] == 0.2
    assert arbiter["mainlib"] == "asap7sc7p5t_slvt"
    assert arbiter["clear_asiclibs"] is True
    assert bin2gray["buffer_outputs"] is True


def test_signoff_passes_only_with_positive_slack_and_zero_drc(tmp_path):
    job = make_signoff_tree(tmp_path)
    result = check_signoff(
        job, {"ok": True, "sha256": "abc"}, expected_clock_ns=0.2
    )

    assert result["passed"] is True
    assert result["clock_fmax_ghz"] == 5.5
    assert result["failures"] == []


def test_signoff_collects_timing_and_physical_failures(tmp_path):
    job = make_signoff_tree(tmp_path, setup=0.0, hold=-1.0, drcs=3)
    result = check_signoff(job, {"ok": False})

    assert result["passed"] is False
    assert len(result["failures"]) == 4
    assert "setup slack" in result["failures"][0]
    assert "hold slack" in result["failures"][1]
    assert "DRC count" in result["failures"][2]
    assert "KLayout" in result["failures"][3]


def test_inspection_cannot_overwrite_input_gds(tmp_path):
    gds = tmp_path / "chip.gds"
    gds.write_bytes(b"gds")

    try:
        inspect_gds(gds, "chip", output_path=gds)
    except ValueError as exc:
        assert "must differ" in str(exc)
    else:
        raise AssertionError("inspection accepted the input as its output")


def test_trajectory_is_one_viewer_compatible_jsonl_record(tmp_path):
    path = tmp_path / "trajectory.jsonl"
    settings = load_gds_config("basic", "bin2gray")
    signoff = {
        "passed": True,
        "failures": [],
        "setup_slack_ps": 10.0,
        "setup_tns_ps": 0.0,
        "hold_slack_ps": 2.0,
        "hold_tns_ps": 0.0,
        "clock_fmax_ghz": 5.5,
        "logic_depth": 2,
        "stdcell_count": 10,
        "stdcell_area_um2": 1.0,
        "utilization": 0.1,
        "detailed_route_drcs": 0,
        "antenna_net_violations": 0,
        "antenna_pin_violations": 0,
        "electrical_drvs": 0,
        "stages": {
            step: {}
            for step in [
                "cleanup.clean",
                "floorplan.pin_placement",
                "place.global",
                "place.repair_design",
                "place.detailed",
                "cts.clock_tree_synthesis",
                "cts.repair_timing",
                "route.global",
            ]
        },
    }
    inspection = {
        "ok": True,
        "top": "bin2gray",
        "layout_cells": 2,
        "bbox_um": {"width": 1.0, "height": 1.0},
        "nonempty_layers": 1,
        "recursive_shapes": 1,
        "sha256": "abc",
    }

    write_trajectory(
        path,
        "basic",
        "bin2gray",
        settings,
        signoff=signoff,
        inspection=inspection,
        attempts=[{"change": "baseline", "passed": True}],
    )

    lines = path.read_text().splitlines()
    assert len(lines) == 1
    record = json.loads(lines[0])
    assert record["schema_version"] == 1
    assert record["messages"][0]["role"] == "system"
    assert record["messages"][1]["role"] == "user"
    assert record["messages"][-1]["role"] == "assistant"
