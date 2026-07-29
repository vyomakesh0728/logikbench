import json
import os
import shutil
import subprocess


_PACKAGE_ROOT = os.path.dirname(os.path.dirname(os.path.abspath(__file__)))
_INSPECTOR = os.path.join(
    _PACKAGE_ROOT, "tools", "klayout", "inspect_gds.py"
)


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
