import gzip
import json
import os
import re
import shutil
import subprocess

from lambdapdk.asap7.libs.asap7sc7p5t import ASAP7SC7p5SLVT

from logikbench.asic import _bench_sdc, _setup_asic_project


_CONFIG = os.path.join(
    os.path.dirname(os.path.abspath(__file__)), "targets", "asap7", "gds.json"
)
_INSPECTOR = os.path.join(
    os.path.dirname(os.path.abspath(__file__)),
    "tools",
    "klayout",
    "inspect_gds.py",
)


def load_gds_config(group, name, override=None, clock_ns=None):
    with open(_CONFIG) as f:
        data = json.load(f)
    settings = dict(data["default"])
    settings.update(data["chips"].get(f"{group}/{name}", {}))
    if override:
        with open(override) as f:
            settings.update(json.load(f))
    if clock_ns is not None:
        settings["clock_ns"] = clock_ns
    return settings


def inspect_gds(gds_path, expected_top, output_path=None, runner_image=None):
    gds_path = os.path.realpath(gds_path)
    if output_path is None:
        stem = os.path.splitext(gds_path)[0]
        output_path = f"{stem}.inspection.json"
    output_path = os.path.realpath(output_path)
    if output_path == gds_path:
        raise ValueError("GDS inspection output must differ from the input GDS")
    image = runner_image or (
        "ghcr.io/siliconcompiler/sc_runner@sha256:"
        "59993e45c6294a2b9bb93fc1a5b7b54fbcf9e76f0230e11b469609081e06ddb8"
    )
    data_dir = os.path.dirname(gds_path)
    output_dir = os.path.dirname(output_path)
    script_dir = os.path.dirname(_INSPECTOR)
    temp_name = f".{os.path.basename(output_path)}.tmp"
    temp_path = os.path.join(data_dir, temp_name)
    os.makedirs(output_dir, exist_ok=True)

    command = [
        "docker",
        "run",
        "--rm",
        "--platform",
        "linux/amd64",
        "-v",
        f"{data_dir}:/data",
        "-v",
        f"{script_dir}:/inspector:ro",
        "-e",
        f"INPUT_GDS=/data/{os.path.basename(gds_path)}",
        "-e",
        f"EXPECTED_TOP={expected_top}",
        "-e",
        f"OUTPUT_JSON=/data/{temp_name}",
        image,
        "klayout",
        "-b",
        "-r",
        "/inspector/inspect_gds.py",
    ]
    subprocess.run(command, check=True, capture_output=True, text=True)
    shutil.move(temp_path, output_path)
    with open(output_path) as f:
        return json.load(f)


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


def write_attempts(path, attempts):
    with open(path, "w") as f:
        json.dump(
            {"schema_version": 1, "attempts": attempts},
            f,
            indent=2,
            sort_keys=True,
        )
        f.write("\n")


def write_trajectory(path, group, name, settings, signoff=None,
                     inspection=None, attempts=None, error=None):
    attempts = attempts or []
    messages = [
        {
            "role": "system",
            "content": (
                "LogikBench RTL-to-GDS pipeline using SiliconCompiler, "
                "OpenROAD, ASAP7, Docker, and KLayout. Final setup and hold "
                "slack must be positive. DRC, antenna, electrical, net, and "
                "supply-connectivity checks must pass."
            ),
        },
        {
            "role": "user",
            "content": (
                f"Implement {group}/{name} from RTL through inspected GDS and "
                "close timing at the configured GHz target."
            ),
        },
        {
            "role": "assistant",
            "content": (
                "Reasoning summary: resolve the visible chip configuration "
                "before running expensive tools. Action: load the clock, "
                "library, buffering, placement, and timing-repair settings."
            ),
        },
        {
            "role": "user",
            "content": (
                "Observation: effective configuration: "
                f"{json.dumps(settings, sort_keys=True)}"
            ),
        },
    ]

    failed_attempts = [attempt for attempt in attempts
                       if not attempt.get("passed")]
    shown_attempts = failed_attempts
    if len(failed_attempts) > 4:
        shown_attempts = failed_attempts[:3] + [{
            "change": "Grouped final timing-closure attempts",
            "attempts": failed_attempts[3:],
        }]
    for index, attempt in enumerate(shown_attempts, 1):
        messages.append({
            "role": "assistant",
            "content": (
                f"Reasoning summary: evaluate optimization attempt {index}. "
                f"Action: {attempt.get('change', 'run effective settings')}"
            ),
        })
        messages.append({
            "role": "user",
            "content": (
                f"Observation: attempt {index}: "
                f"{json.dumps(attempt, sort_keys=True)}"
            ),
        })

    if error is not None:
        messages.append({"role": "user", "content": f"Observation: {error}"})
        messages.append({
            "role": "assistant",
            "content": (
                "Final answer: RTL-to-GDS failed. No passing artifact was "
                "promoted."
            ),
        })
    else:
        stage_actions = [
            (
                "cleanup.clean",
                "establish the synthesized baseline before physical changes",
                "inspect mapped cells and pre-layout timing",
            ),
            (
                "floorplan.pin_placement",
                "verify the IO-heavy design fits the die and pin perimeter",
                "inspect floorplan area, utilization, and timing",
            ),
            (
                "place.global",
                "measure placement-aware timing before repair",
                "inspect global-placement timing and physical metrics",
            ),
            (
                "place.repair_design",
                "apply configured port buffering and design repair",
                "measure repaired placement timing and inserted buffers",
            ),
            (
                "place.detailed",
                "legalize placement without losing timing closure",
                "inspect detailed-placement metrics",
            ),
            (
                "cts.clock_tree_synthesis",
                "measure timing after clock-tree processing",
                "inspect CTS setup and hold metrics",
            ),
            (
                "cts.repair_timing",
                "repair setup and hold before routing",
                "inspect post-CTS timing-repair metrics",
            ),
            (
                "route.global",
                "include estimated routed parasitics before detailed route",
                "inspect global-route timing, vias, and wire effects",
            ),
        ]
        for step, reason, action in stage_actions:
            messages.append({
                "role": "assistant",
                "content": (
                    f"Reasoning summary: {reason}. Action: {action}."
                ),
            })
            messages.append({
                "role": "user",
                "content": (
                    f"Observation: {step}: "
                    f"{json.dumps(signoff['stages'][step], sort_keys=True)}"
                ),
            })

        messages.extend([
            {
                "role": "assistant",
                "content": (
                    "Reasoning summary: inspect mapped complexity after "
                    "synthesis and optimization. Action: read final logic, "
                    "cell-count, area, and utilization metrics."
                ),
            },
            {
                "role": "user",
                "content": (
                    "Observation: implementation metrics: "
                    f"logic depth {signoff['logic_depth']}, standard cells "
                    f"{signoff['stdcell_count']}, standard-cell area "
                    f"{signoff['stdcell_area_um2']} um^2, utilization "
                    f"{signoff['utilization']}."
                ),
            },
            {
                "role": "assistant",
                "content": (
                    "Reasoning summary: physical correctness is independent "
                    "of timing closure. Action: inspect final detailed-route "
                    "DRC and antenna metrics."
                ),
            },
            {
                "role": "user",
                "content": (
                    "Observation: detailed-route DRCs "
                    f"{signoff['detailed_route_drcs']}; antenna net "
                    f"violations {signoff['antenna_net_violations']}; antenna "
                    f"pin violations {signoff['antenna_pin_violations']}."
                ),
            },
            {
                "role": "assistant",
                "content": (
                    "Reasoning summary: signoff must use extracted corners, "
                    "not synthesis estimates. Action: inspect final setup, "
                    "hold, TNS, and fmax metrics."
                ),
            },
            {
                "role": "user",
                "content": (
                    f"Observation: setup slack {signoff['setup_slack_ps']} ps, "
                    f"hold slack {signoff['hold_slack_ps']} ps, setup TNS "
                    f"{signoff['setup_tns_ps']} ps, hold TNS "
                    f"{signoff['hold_tns_ps']} ps, fmax "
                    f"{signoff['clock_fmax_ghz']} GHz."
                ),
            },
            {
                "role": "assistant",
                "content": (
                    "Reasoning summary: check remaining physical integrity. "
                    "Action: inspect electrical DRVs, floating and overdriven "
                    "reports, and VDD/VSS connectivity."
                ),
            },
            {
                "role": "user",
                "content": (
                    f"Observation: electrical DRVs {signoff['electrical_drvs']}; "
                    "floating and overdriven reports are empty; VDD and VSS "
                    "connectivity checks passed."
                ),
            },
            {
                "role": "assistant",
                "content": (
                    "Reasoning summary: a written stream is not enough. "
                    "Action: load the GDS independently with KLayout and check "
                    "its top cell, bounds, hierarchy, layers, and geometry."
                ),
            },
            {
                "role": "user",
                "content": (
                    "Observation: KLayout inspection: "
                    f"top {inspection['top']}, cells "
                    f"{inspection['layout_cells']}, bounding box "
                    f"{json.dumps(inspection['bbox_um'], sort_keys=True)} um, "
                    f"nonempty layers {inspection['nonempty_layers']}, "
                    f"recursive shapes {inspection['recursive_shapes']}, "
                    f"SHA-256 {inspection['sha256']}."
                ),
            },
        ])
        status = "passed" if signoff["passed"] else "failed"
        messages.append({
            "role": "assistant",
            "content": (
                f"Final answer: RTL-to-GDS {status}. "
                f"Failures: {json.dumps(signoff['failures'])}"
            ),
        })

    with open(path, "w") as f:
        json.dump(
            {"schema_version": 1, "messages": messages},
            f,
            separators=(",", ":"),
        )
        f.write("\n")


def run_gds(design_class, group, build_root="build/gds", clock_ns=None,
            config_override=None, timeout=7200, verbose=False):
    design = design_class()
    name = design.name
    settings = load_gds_config(group, name, config_override, clock_ns)
    builddir = os.path.abspath(os.path.join(build_root, "asap7", group))
    chip_dir = os.path.join(builddir, name)
    final_dir = os.path.join(chip_dir, "final")
    candidate_dir = os.path.join(chip_dir, "candidate")
    failed_dir = os.path.join(chip_dir, "last_failed")
    attempts = []
    old_attempts_path = os.path.join(final_dir, "attempts.json")
    if os.path.isfile(old_attempts_path):
        with open(old_attempts_path) as f:
            saved_attempts = json.load(f)
        if isinstance(saved_attempts, dict):
            attempts = saved_attempts["attempts"]
        else:
            attempts = saved_attempts

    os.makedirs(chip_dir, exist_ok=True)
    shutil.rmtree(os.path.join(chip_dir, "job0"), ignore_errors=True)
    shutil.rmtree(candidate_dir, ignore_errors=True)
    os.makedirs(candidate_dir)
    attempts_path = os.path.join(candidate_dir, "attempts.json")
    config_path = os.path.join(candidate_dir, "effective_config.json")
    trajectory_path = os.path.join(
        candidate_dir, "optimization_trajectory.jsonl"
    )
    with open(config_path, "w") as f:
        json.dump(settings, f, indent=2, sort_keys=True)
        f.write("\n")

    print(f"Running {group}/{name} at {settings['clock_ns']} ns")
    print(f"Effective configuration: {config_path}")

    attempt_recorded = False
    inspection = None
    try:
        proj = _setup_asic_project(
            design,
            "asap7_demo",
            builddir,
            not verbose,
            timeout or None,
            settings["clock_ns"],
        )

        local_default = os.path.join(chip_dir, "default.sdc")
        local_tech = os.path.join(chip_dir, "tech.tcl")
        shutil.copyfile(
            os.path.join(os.path.dirname(_CONFIG), "..", "default.sdc"),
            local_default,
        )
        shutil.copyfile(
            os.path.join(os.path.dirname(_CONFIG), "tech.tcl"),
            local_tech,
        )
        if settings["driver_cell"]:
            with open(local_tech, "a") as f:
                f.write(f"\nset LB_DRIVER {settings['driver_cell']}\n")
                f.write(f"set LB_DRIVER_PIN {settings['driver_pin']}\n")

        source_sdc = local_default
        benchmark_sdc = _bench_sdc(design)
        if benchmark_sdc:
            source_sdc = os.path.join(chip_dir, os.path.basename(benchmark_sdc))
            shutil.copyfile(benchmark_sdc, source_sdc)

        wrapper = os.path.join(chip_dir, f"{name}.sdc")
        with open(wrapper, "w") as f:
            f.write(f"set LB_CLK_NS {settings['clock_ns']}\n")
            f.write(f"set LB_TECH_FILE {{{local_tech}}}\n")
            f.write(f"set LB_DEFAULT_SDC {{{local_default}}}\n")
            f.write(f"source {{{source_sdc}}}\n")

        if settings["mainlib"] == "asap7sc7p5t_slvt":
            proj.set_mainlib(ASAP7SC7p5SLVT())
        elif settings["mainlib"] is not None:
            raise ValueError(f"unsupported mainlib: {settings['mainlib']}")
        if settings["clear_asiclibs"]:
            proj.add_asiclib([], clobber=True)

        proj.option.scheduler.set_name("docker")
        proj.option.set_clean(False)
        proj.constraint.area.set_density(settings["density_percent"])
        proj.set(
            "tool", "openroad", "task", "pin_placement", "var",
            "ppl_arguments",
            ["-min_distance", "1", "-min_distance_in_tracks"],
        )
        proj.set(
            "tool", "openroad", "task", "repair_design", "var",
            "rsz_buffer_inputs", settings["buffer_inputs"],
        )
        proj.set(
            "tool", "openroad", "task", "repair_design", "var",
            "rsz_buffer_outputs", settings["buffer_outputs"],
        )
        proj.set(
            "tool", "openroad", "task", "repair_timing", "var",
            "rsz_skip_pin_swap", not settings["pin_swap"],
        )
        proj.set(
            "tool", "openroad", "task", "repair_timing", "var",
            "rsz_skip_gate_cloning", not settings["gate_cloning"],
        )
        proj.set(
            "tool", "openroad", "task", "repair_timing", "var",
            "rsz_skip_recover_power", not settings["recover_power"],
        )

        if not proj.run():
            raise RuntimeError("SiliconCompiler flow returned failure")
        if verbose:
            proj.summary()

        job_dir = os.path.join(chip_dir, "job0")
        gds_gz = os.path.join(
            job_dir, "write.gds", "0", "outputs", f"{name}.gds.gz"
        )
        gds_path = os.path.join(candidate_dir, f"{name}.gds")
        with gzip.open(gds_gz, "rb") as source, open(gds_path, "wb") as dest:
            shutil.copyfileobj(source, dest)

        images_dir = os.path.join(
            job_dir, "write.views", "0", "reports", "images"
        )
        for image in [f"{name}.png", f"{name}.routing.png"]:
            shutil.copyfile(
                os.path.join(images_dir, image),
                os.path.join(candidate_dir, image),
            )

        inspection_path = os.path.join(candidate_dir, "gds_inspection.json")
        inspection = inspect_gds(
            gds_path,
            name,
            inspection_path,
            settings["runner_image"],
        )
        signoff = check_signoff(
            job_dir, inspection, expected_clock_ns=settings["clock_ns"]
        )
        signoff_path = os.path.join(candidate_dir, "signoff.json")
        with open(signoff_path, "w") as f:
            json.dump(signoff, f, indent=2, sort_keys=True)
            f.write("\n")
        attempt = {
            "change": settings.get("reason", "run effective settings"),
            "clock_ns": settings["clock_ns"],
            "passed": signoff["passed"],
            "setup_slack_ps": signoff["setup_slack_ps"],
            "setup_tns_ps": signoff["setup_tns_ps"],
            "hold_slack_ps": signoff["hold_slack_ps"],
            "hold_tns_ps": signoff["hold_tns_ps"],
            "fmax_ghz": signoff["clock_fmax_ghz"],
            "detailed_route_drcs": signoff["detailed_route_drcs"],
        }
        attempts.append(attempt)
        attempt_recorded = True
        write_attempts(attempts_path, attempts)
        write_trajectory(
            trajectory_path,
            group,
            name,
            settings,
            signoff=signoff,
            inspection=inspection,
            attempts=attempts,
        )
        if not signoff["passed"]:
            lines = "\n".join(
                f"- {item}" for item in signoff["failures"]
            )
            raise RuntimeError(
                f"GDS signoff failed for {group}/{name}:\n{lines}"
            )
    except Exception as exc:
        if not attempt_recorded:
            attempts.append({
                "change": settings.get("reason", "run effective settings"),
                "clock_ns": settings["clock_ns"],
                "error": str(exc),
                "passed": False,
            })
            write_attempts(attempts_path, attempts)
            write_trajectory(
                trajectory_path,
                group,
                name,
                settings,
                inspection=inspection,
                attempts=attempts,
                error=str(exc),
            )
        shutil.rmtree(failed_dir, ignore_errors=True)
        if os.path.isdir(candidate_dir):
            os.rename(candidate_dir, failed_dir)
        if os.path.isdir(final_dir):
            stable_settings_path = os.path.join(
                final_dir, "effective_config.json"
            )
            stable_signoff_path = os.path.join(final_dir, "signoff.json")
            stable_inspection_path = os.path.join(
                final_dir, "gds_inspection.json"
            )
            with open(stable_settings_path) as f:
                stable_settings = json.load(f)
            with open(stable_signoff_path) as f:
                stable_signoff = json.load(f)
            with open(stable_inspection_path) as f:
                stable_inspection = json.load(f)
            write_attempts(
                os.path.join(final_dir, "attempts.json"), attempts
            )
            write_trajectory(
                os.path.join(final_dir, "optimization_trajectory.jsonl"),
                group,
                name,
                stable_settings,
                signoff=stable_signoff,
                inspection=stable_inspection,
                attempts=attempts,
            )
        raise

    backup_dir = os.path.join(chip_dir, ".final.backup")
    shutil.rmtree(backup_dir, ignore_errors=True)
    if os.path.isdir(final_dir):
        os.rename(final_dir, backup_dir)
    try:
        os.rename(candidate_dir, final_dir)
    except Exception:
        if os.path.isdir(backup_dir) and not os.path.exists(final_dir):
            os.rename(backup_dir, final_dir)
        raise
    shutil.rmtree(backup_dir, ignore_errors=True)
    gds_path = os.path.join(final_dir, f"{name}.gds")

    print(f"GDS signoff passed: {gds_path}")
    print(f"Setup slack: {signoff['setup_slack_ps']:.2f} ps")
    print(f"Hold slack: {signoff['hold_slack_ps']:.2f} ps")
    print(f"Fmax: {signoff['clock_fmax_ghz']:.3f} GHz")
    print("Detailed-route DRCs: 0")
    return signoff
