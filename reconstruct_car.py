"""Local offline reconstruction bridge. Requires Meshroom and Blender executables."""

import argparse
import shutil
import subprocess
import sys
from pathlib import Path


def main():
    parser = argparse.ArgumentParser(
        description="Build GLB from photographs uploaded to an AutoValue listing"
    )
    parser.add_argument("--car-id", type=int, required=True)
    parser.add_argument("--meshroom", required=True, help="Path to meshroom_batch executable")
    parser.add_argument("--blender", required=True, help="Path to Blender executable (4.x+)")
    args = parser.parse_args()
    from main import DATA, ROOT, db, media_file

    with db() as c:
        car = c.execute("SELECT id FROM cars WHERE id=?", (args.car_id,)).fetchone()
        photos = c.execute(
            "SELECT path FROM car_photos WHERE car_id=? ORDER BY id", (args.car_id,)
        ).fetchall()
    if not car:
        parser.error("Listing not found")
    if len(photos) < 20:
        parser.error(
            "Upload at least 20 overlapping photographs of the same car; more may be needed."
        )
    for executable in (args.meshroom, args.blender):
        if not Path(executable).is_file() and not shutil.which(executable):
            parser.error("Executable not found: " + executable)
    import uuid

    job = DATA / "reconstruction_jobs" / f"car_{args.car_id}_{uuid.uuid4().hex[:10]}"
    images = job / "images"
    images.mkdir(parents=True)
    for i, row in enumerate(photos):
        src = media_file(row["path"])
        if not src.is_file():
            parser.error("Missing uploaded image: " + src.name)
        shutil.copy2(src, images / f"{i:03d}{src.suffix}")
    output = job / "meshroom"
    output.mkdir()
    print("Reconstruction may take a long time. Logs are in the job folder.", flush=True)
    with (job / "meshroom.log").open("w", encoding="utf-8") as log:
        subprocess.run(
            [
                args.meshroom,
                "--input",
                str(images),
                "--output",
                str(output),
                "--cache",
                str(job / "cache"),
            ],
            stdout=log,
            stderr=subprocess.STDOUT,
            check=True,
        )
    objects = sorted(output.rglob("*.obj"))
    if not objects:
        raise SystemExit(
            "No OBJ created. Review meshroom.log; reconstruction can fail on reflective cars."
        )
    mesh = next((x for x in objects if x.name == "texturedMesh.obj"), objects[0])
    glb = job / "car.glb"
    with (job / "blender.log").open("w", encoding="utf-8") as log:
        subprocess.run(
            [
                args.blender,
                "--background",
                "--python",
                str(ROOT / "convert_mesh.py"),
                "--",
                str(mesh),
                str(glb),
            ],
            stdout=log,
            stderr=subprocess.STDOUT,
            check=True,
        )
    if not glb.is_file() or glb.stat().st_size < 20:
        raise SystemExit("No GLB created. Review blender.log")
    print("Created: " + str(glb))
    print(f"Inspect the model, then upload it at http://127.0.0.1:8000/cars/{args.car_id}/media")


if __name__ == "__main__":
    try:
        main()
    except subprocess.CalledProcessError as exc:
        sys.exit(
            f"Reconstruction failed at external tool (exit {exc.returncode}); inspect job logs."
        )
