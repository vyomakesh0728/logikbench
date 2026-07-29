import gzip
import json
import os
import shutil

from lambdapdk.asap7.libs.asap7sc7p5t import ASAP7SC7p5SLVT

from logikbench.asic import _bench_sdc, _setup_asic_project

from .config import CONFIG_PATH, load_gds_config
from .inspection import inspect_gds
from .signoff import check_signoff
from .trajectory import write_attempts, write_trajectory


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
            os.path.join(os.path.dirname(CONFIG_PATH), "..", "default.sdc"),
            local_default,
        )
        shutil.copyfile(
            os.path.join(os.path.dirname(CONFIG_PATH), "tech.tcl"),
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
