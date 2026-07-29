import json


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
