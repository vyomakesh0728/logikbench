import json
import os
import re


def collect_stage_metrics(job_dir):
    stages = {}
    for step in [
        "cleanup.clean",
        "floorplan.pin_placement",
        "place.global",
        "place.repair_design",
        "place.detailed",
        "cts.clock_tree_synthesis",
        "cts.repair_timing",
        "route.global",
        "route.antenna_repair",
        "route.detailed",
        "write.views",
    ]:
        path = os.path.join(job_dir, step, "0", "reports", "metrics.json")
        with open(path) as f:
            metrics = json.load(f)
        fmax_hz = metrics.get("sc__metric__timing__fmax")
        stages[step] = {
            "setup_slack_ps": metrics.get("sc__metric__timing__setup__ws"),
            "setup_tns_ps": metrics.get("sc__metric__timing__setup__tns"),
            "hold_slack_ps": metrics.get("sc__metric__timing__hold__ws"),
            "hold_tns_ps": metrics.get("sc__metric__timing__hold__tns"),
            "fmax_ghz": fmax_hz * 1e-9 if fmax_hz is not None else None,
            "drcs": metrics.get("sc__step__route__drc_errors"),
            "antenna_nets": metrics.get(
                "sc__step__antenna__violating__nets"
            ),
            "antenna_pins": metrics.get(
                "sc__step__antenna__violating__pins"
            ),
            "instances": metrics.get(
                "sc__metric__design__instance__count"
            ),
            "stdcells": metrics.get(
                "sc__metric__design__instance__count__stdcell"
            ),
            "stdcell_area_um2": metrics.get(
                "sc__metric__design__instance__area__stdcell"
            ),
            "utilization": metrics.get(
                "sc__metric__design__instance__utilization"
            ),
            "timing_buffers": metrics.get(
                "sc__cellarea__design__instance__count__class:"
                "timing_repair_buffer"
            ),
        }
    return stages


def check_signoff(job_dir, inspection, expected_clock_ns=None):
    views_dir = os.path.join(job_dir, "write.views", "0")
    route_dir = os.path.join(job_dir, "route.detailed", "0")
    antenna_dir = os.path.join(job_dir, "route.antenna_repair", "0")

    with open(os.path.join(views_dir, "reports", "metrics.json")) as f:
        views = json.load(f)
    with open(os.path.join(route_dir, "reports", "metrics.json")) as f:
        route = json.load(f)
    with open(os.path.join(antenna_dir, "reports", "metrics.json")) as f:
        antenna = json.load(f)
    with open(os.path.join(views_dir, "write.views.log")) as f:
        views_log = f.read()
    sdc_files = [name for name in os.listdir(os.path.join(views_dir, "outputs"))
                 if name.endswith(".sdc")]
    with open(os.path.join(views_dir, "outputs", sdc_files[0])) as f:
        output_sdc = f.read()

    setup_ps = views.get("sc__metric__timing__setup__ws")
    hold_ps = views.get("sc__metric__timing__hold__ws")
    setup_tns_ps = views.get("sc__metric__timing__setup__tns")
    hold_tns_ps = views.get("sc__metric__timing__hold__tns")
    fmax_hz = views.get("sc__metric__timing__fmax")
    drcs = route.get("sc__step__route__drc_errors")
    antenna_nets = antenna.get("sc__step__antenna__violating__nets")
    antenna_pins = antenna.get("sc__step__antenna__violating__pins")
    unconstrained = views.get("sc__metric__timing__unconstrained")
    timing_clocks = views.get("sc__metric__timing__clocks")

    failures = []
    if setup_ps is None or setup_ps <= 0:
        failures.append(f"setup slack must be positive, got {setup_ps} ps")
    if hold_ps is None or hold_ps <= 0:
        failures.append(f"hold slack must be positive, got {hold_ps} ps")
    if setup_tns_ps != 0:
        failures.append(f"setup TNS must be zero, got {setup_tns_ps} ps")
    if hold_tns_ps != 0:
        failures.append(f"hold TNS must be zero, got {hold_tns_ps} ps")
    if fmax_hz is None:
        failures.append("fmax metric is missing")
    if unconstrained != 0:
        failures.append(f"unconstrained path count must be zero, got {unconstrained}")
    if timing_clocks is None or timing_clocks < 1:
        failures.append(f"at least one timing clock is required, got {timing_clocks}")
    if expected_clock_ns is not None:
        match = re.search(r"create_clock[^\n]*-period\s+([0-9.]+)", output_sdc)
        expected_ps = expected_clock_ns * 1000
        actual_ps = float(match.group(1)) if match else None
        if actual_ps is None or abs(actual_ps - expected_ps) > 0.01:
            failures.append(
                f"clock period must be {expected_ps} ps, got {actual_ps} ps"
            )
    if drcs != 0:
        failures.append(f"detailed-route DRC count must be zero, got {drcs}")
    if antenna_nets != 0:
        failures.append(
            f"antenna net violation count must be zero, got {antenna_nets}"
        )
    if antenna_pins != 0:
        failures.append(
            f"antenna pin violation count must be zero, got {antenna_pins}"
        )

    drv_keys = [
        "sc__metric__timing__drv__max_slew",
        "sc__metric__timing__drv__max_cap",
        "sc__metric__timing__drv__max_fanout",
        "sc__metric__timing__drv__floating__nets",
        "sc__metric__timing__drv__floating__pins",
        "sc__metric__timing__drv__overdriven__nets",
        "sc__metric__timing__drv__overdriven__nets_parallel",
    ]
    for key in drv_keys:
        value = views.get(key)
        if value != 0:
            failures.append(f"{key} must be zero, got {value}")

    for report in ["floating_nets.rpt", "overdriven_nets.rpt"]:
        path = os.path.join(views_dir, "reports", report)
        with open(path) as f:
            content = f.read().strip()
        if content:
            failures.append(f"{report} is not empty")

    for net in ["VDD", "VSS"]:
        text = f"All shapes on net {net} are connected."
        if text not in views_log:
            failures.append(f"supply connectivity not confirmed for {net}")

    if not inspection.get("ok"):
        failures.append("KLayout GDS inspection did not pass")

    return {
        "passed": not failures,
        "failures": failures,
        "clock_fmax_ghz": fmax_hz * 1e-9 if fmax_hz is not None else None,
        "setup_slack_ps": setup_ps,
        "setup_tns_ps": setup_tns_ps,
        "hold_slack_ps": hold_ps,
        "hold_tns_ps": hold_tns_ps,
        "detailed_route_drcs": drcs,
        "antenna_net_violations": antenna_nets,
        "antenna_pin_violations": antenna_pins,
        "electrical_drvs": sum(views.get(key, 0) for key in drv_keys),
        "logic_depth": views.get("sc__metric__design__logic__depth"),
        "instance_count": views.get("sc__metric__design__instance__count"),
        "stdcell_count": views.get(
            "sc__metric__design__instance__count__stdcell"
        ),
        "stdcell_area_um2": views.get(
            "sc__metric__design__instance__area__stdcell"
        ),
        "die_area_um2": views.get("sc__metric__design__die__area"),
        "utilization": views.get(
            "sc__metric__design__instance__utilization"
        ),
        "power_w": views.get("sc__metric__power__total"),
        "gds_sha256": inspection.get("sha256"),
        "stages": collect_stage_metrics(job_dir),
    }
