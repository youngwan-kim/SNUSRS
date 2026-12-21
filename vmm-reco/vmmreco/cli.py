"""vmmreco on the command line. Every command does the same as the interface, with the same code."""
import argparse
import json
import shlex
import sys
from pathlib import Path

from vmmreco import geometry as geo
from vmmreco import preview
from vmmreco import project as prj
from vmmreco import results as res
from vmmreco import runs
from vmmreco.capture import MAX_HITS, CaptureError, read_capture, repair, zero_snaplen
from vmmreco.convert import LOG, ConvertError, command, find_program, jobs_for, need_program

LEVEL = {"error": "ERROR  ", "warning": "Warning", "info": "Note   "}


def _print_checks(found: list[dict]) -> int:
    for c in found:
        print(f"{LEVEL[c['level']]}  {c['text']}")
    return int(any(c["level"] == "error" for c in found))


def _write(path: Path, text: str, force: bool):
    try:
        with open(path, "w" if force else "x") as f:
            f.write(text)
    except FileExistsError:
        raise geo.GeometryError(f"{path} exists already; use --force to replace it") from None
    print(f"Written: {path}")


def _load(path):
    return _load_project(path)["geometry"]


def _load_project(path):
    project, notes = prj.load(path)
    for note in notes:
        print(f"{LEVEL['warning']}  {note}")
    return project


def info(args):
    subruns = runs.subruns(args.capture) if Path(args.capture).expanduser().is_dir() else []
    if Path(args.capture).expanduser().is_dir() and not subruns:
        raise CaptureError(f"{args.capture} is a folder, but not a run of vmm-web")
    capture = read_capture(subruns[0] if subruns else args.capture, None if args.all else args.hits)
    vmms = capture.vmms()
    if subruns and not args.json:
        print(f"Run {Path(args.capture).expanduser().resolve().name}: {len(subruns)} subruns; the first one follows")
        for sub in subruns:
            print(f"  {sub.parent.name}/{sub.name}  {sub.stat().st_size / 1e6:.1f} MB")
    if args.json:
        print(json.dumps({"subruns": [str(s) for s in subruns], "zero_snaplen": capture.zero_snaplen, "hits": capture.n_hits, "frames": capture.frames, "lost_frames": capture.lost_frames,
                          "sample": capture.truncated, "notes": capture.notes, "vmms": vmms}))
        return 0
    print(f"{capture.path.name}: {capture.n_hits} hits in {capture.frames} frames, {capture.lost_frames} lost"
          + (" (first part of the file; --all reads everything)" if capture.truncated else ""))
    for note in capture.notes:
        print(f"{LEVEL['info']}  {note}")
    print("\n FEC  VMM  hybrid        hits  channels with hits")
    for v in vmms:
        print(f"{v['fec']:4} {v['vmm']:4} {v['vmm'] // 2:7} {v['hits']:11}  {sum(map(bool, v['channels'])):3} of 64")
    return 0


def geometry_check(args):
    geometry = _load(args.geometry)
    vmms = read_capture(args.capture, args.hits).vmms() if args.capture else None
    found = geo.checks(geometry, vmms)
    for d in geometry["detectors"]:
        size = " × ".join(map(str, d["size"]))
        print(f"Detector {d['id']}: {size} {d['kind']}, VMM "
              + ", ".join(geo.key(e) for e in geometry["vmms"] if d["id"] in e["detector"]))
    status = _print_checks(found)
    if not found:
        print("No problems found")
    return status


def _range(text: str) -> tuple[float, float]:
    try:
        low, high = (float(v) for v in text.split(","))
    except ValueError:
        raise argparse.ArgumentTypeError("write e.g. 700,1200") from None
    if low >= high:
        raise argparse.ArgumentTypeError("the first number must be the lower one")
    return low, high


def _size(text: str) -> list[int]:
    try:
        size = [int(x) for x in text.lower().split("x")]
    except ValueError:
        size = []
    if len(size) not in (1, 2) or min(size) < 1:
        raise argparse.ArgumentTypeError("write e.g. 256x256")
    return size


def geometry_new(args):
    operations = []
    if args.vmm or args.from_vmm_web:
        if args.vmm:
            geometry = geo.from_strip_map(args.vmm, args.axis or "", args.swap)
        else:
            geometry, saved = geo.load_strip_map()
            print(f"Strip map of vmm-web ({geo.strip_map_file()}): -vmm {saved.get('vmm')}"
                  + (f" -axis {saved['axis']}" if saved.get("axis") else "") + (" odd/even swapped" if saved.get("swap") else ""))
        status = _print_checks(geo.checks(geometry))
        _write(Path(args.output), geo.sdat_text(geometry), args.force)
        return status
    if args.strips:
        operations.append({"op": "add_detector", "kind": "strips", "size": args.strips, "detector": args.detector})
        for plane, names in enumerate((args.x, args.y)):
            for i, name in enumerate(filter(None, (names or "").split(","))):
                operations.append({"op": "place", "vmm": name.strip(), "detector": args.detector, "plane": plane,
                                   "start": 64 * i})
    else:
        if len(args.pads) != 2:
            raise geo.GeometryError("--pads needs two numbers, e.g. 8x8")
        operations.append({"op": "add_detector", "kind": "pads", "size": args.pads, "detector": args.detector})
        columns = max(1, args.pads[0] // 8)
        for i, name in enumerate(filter(None, (args.x or "").split(","))):
            operations.append({"op": "place_pads", "vmm": name.strip(), "detector": args.detector,
                               "x": 8 * (i % columns), "y": 8 * (i // columns)})
    names = [o["vmm"] for o in operations if "vmm" in o]
    if len(set(names)) != len(names):
        raise geo.GeometryError("A VMM is given twice")
    geometry = geo.edit(geo.empty(), operations)
    if not geometry["vmms"]:
        raise geo.GeometryError("Give the VMMs with --x and --y")
    status = _print_checks(geo.checks(geometry))
    _write(Path(args.output), geo.sdat_text(geometry), args.force)
    return status


def make_preview(args):
    geometry = _load(args.geo)
    capture = read_capture(args.capture, None if args.all else args.hits)
    _write(Path(args.output), preview.report(capture, geometry, args.window, args.bc, args.tac), args.force)
    return 0


def convert(args):
    project = _load_project(args.project or args.geo)
    geometry, values = project["geometry"], project["parameters"] or {}
    for assignment in args.set or []:
        prj.set_value(values, geometry, assignment)
    project["parameters"] = prj.parameters(values, geometry)
    if _print_checks([c for c in geo.checks(geometry) if c["level"] != "info"]) and not args.force:
        raise prj.ProjectError("The geometry has errors; --force converts anyway")
    if args.save:
        print(f"Written: {prj.save(project, args.save)}")
    if args.dry_run:
        for c in args.captures:
            for capture in runs.subruns(c) or [Path(c)]:
                print(shlex.join(command(find_program() or "convertFile", capture, project)))
        return 0
    need_program()
    jobs = jobs_for(args.captures, project, Path(args.output) if args.output else None)
    failed, shown = 0, set()
    for job in jobs:
        if job.run_folder and job.run_folder not in shown:
            shown.add(job.run_folder)
            print(f"Run, all subruns together: {job.run_folder}")
        print(f"{job.public()['name']} … ", end="", flush=True)
        try:
            job.run()
        except KeyboardInterrupt:
            job.cancel()
            print("stopped")
            return 130
        if job.state == "done":
            print(f"{job.seconds:.1f} s" + (" (corrected copy, packet size limit was 0)" if job.repaired else "")
                  + f"\n  {job.root}")
        else:
            failed += 1
            print(f"failed\n  {job.message}" + (f"\n  see {job.folder / LOG}" if job.folder else ""))
    return int(failed > 0)


def fix(args):
    with open(Path(args.capture).expanduser(), "rb") as f:
        if not zero_snaplen(f.read(1 << 16)):
            print(f"{args.capture} has no packet size limit of 0; nothing to correct")
            return 0
    target = Path(args.output).expanduser()
    if target.exists() and not args.force:
        raise CaptureError(f"{target} exists already; use --force to replace it")
    print(f"Written: {target} ({repair(args.capture, target)} packet size limit(s) set to 262144)")
    return 0


def results(args):
    for path in args.files:
        r = res.open_result(path)
        print(f"{r.path}  (whole run: {', '.join(p.path.parent.name for p in r.parts)})" if r.parts else r.path)
        for d in r.detectors():
            found = res.plots([r], d, fe55=args.fe55, fit_range=args.fit_range, cells=args.cells)
            info, by = found["files"][0], {p["name"]: p for p in found["plots"]}
            print(f"  Detector {d} ({'pads' if found['pads'] else 'strips'})")
            for label, value in (("hits", info["hits"]), ("clusters", info["clusters"])):
                if value is not None:
                    print(f"    {label:24} {value}")
            if info["copies"]:
                print("    (vmm-sdat wrote every cluster twice; counted once here)")
            for p in info["matched"] or []:
                print(f"    clusters of plane {p['plane']}      {p['clusters']}, {100 * p['matched']:.0f} % matched with the other plane")
            for name in ("size0", "size1", "size2", "charge0", "charge1", "charge2", "sharing", "delta"):
                if name in by and by[name]["mean"][0] is not None:
                    unit = {"charge": " ADC", "delta": " ns"}.get(name.rstrip("012"), "")
                    print(f"    {by[name]['title'].lower():24} mean {by[name]['mean'][0]:.4g}, median {by[name]['median'][0]:.4g}{unit}")
            peak = by.get("energy", {}).get("fit", [None])[0]
            if peak:
                print(f"    {'energy peak':24} {peak['mean']:.1f} ± {peak['mean_error']:.1f} ADC, FWHM {peak['fwhm']:.1f} ADC = "
                      f"{peak['resolution']:.1f} % (fit {peak['low']:.0f}–{peak['high']:.0f} ADC, χ²/ndf {peak['chi2_ndf']:.2f})")
                if args.fe55:
                    print(f"    {'escape peak':24} " + (f"{peak['escape']['mean']:.1f} ADC, {peak['ratio']:.3f} of the main peak"
                                                        if peak.get("escape") else "not found"))
            elif "energy" in by:
                print(f"    {'energy peak':24} no fit (too few clusters, or no peak in the range)")
            if "gain" in by and by["gain"]["spread"][0] is not None:
                g = by["gain"]
                used = sum(v is not None for row in g["values"][0] for v in row)
                print(f"    {'gain uniformity':24} RMS / mean {100 * g['spread'][0]:.1f} % over {used} of "
                      f"{args.cells}×{args.cells} cells (≥ {g['min']} clusters each)")
    return 0


def gui(args):
    from vmmreco.server import serve
    serve(args.capture, args.port, not args.no_browser, args.window)
    return 0


def parser() -> argparse.ArgumentParser:
    p = argparse.ArgumentParser(prog="vmmreco", description="Geometry, conversion and results of VMM3a/SRS captures")
    commands = p.add_subparsers(dest="command", required=True)

    def reading(c):
        c.add_argument("--hits", type=int, default=MAX_HITS, help=f"read about this many hits (default {MAX_HITS})")
        c.add_argument("--all", action="store_true", help="read the whole file")

    c = commands.add_parser("info", help="FECs, VMMs and hits in a capture")
    c.add_argument("capture", help="pcapng or pcap file, or the folder of a run of vmm-web")
    c.add_argument("--json", action="store_true")
    reading(c)
    c.set_defaults(run=info)

    g = commands.add_parser("geometry", help="check or make a geometry file").add_subparsers(
        dest="action", required=True)
    c = g.add_parser("check", help="look for mistakes; with a capture, also compare with the data")
    c.add_argument("geometry")
    c.add_argument("capture", nargs="?")
    c.add_argument("--hits", type=int, default=MAX_HITS)
    c.set_defaults(run=geometry_check)
    c = g.add_parser("new", help="make a regular geometry")
    kind = c.add_mutually_exclusive_group(required=True)
    kind.add_argument("--strips", type=_size, metavar="256x256", help="strips in x and y")
    kind.add_argument("--pads", type=_size, metavar="8x8", help="pads in x and y, 8x8 per VMM")
    kind.add_argument("--vmm", metavar="'[[0,0,2,0],…]'", help="strips from a map like vmm-web's Strip map and "
                      "convertFile's old -vmm: [detector, plane, fec, vmm], 64 strips per VMM in order")
    kind.add_argument("--from-vmm-web", action="store_true", help="the strip map saved by vmm-web "
                      "(~/snusrs_data/strip_map.json, or in SNUSRS_DATA_DIR)")
    c.add_argument("--axis", metavar="'[[[0,1],1]]'", help="with --vmm: planes counted from the other end")
    c.add_argument("--swap", action="store_true", help="with --vmm: odd and even channels swapped (gem_swapped)")
    c.add_argument("--x", metavar="2.0,2.1", help="VMMs (FEC.VMM) of plane 0 in order, or all VMMs for pads")
    c.add_argument("--y", metavar="2.2,2.3", help="VMMs of plane 1 in order")
    c.add_argument("--detector", type=int, default=0)
    c.add_argument("-o", "--output", required=True)
    c.add_argument("--force", action="store_true", help="replace an existing file")
    c.set_defaults(run=geometry_new)

    c = commands.add_parser("preview", help="write a page with hit maps and the mapping check")
    c.add_argument("capture")
    c.add_argument("--geo", required=True)
    c.add_argument("-o", "--output", default="preview.html")
    c.add_argument("--window", type=float, default=preview.WINDOW_NS, help="ns, for hits at the same time")
    c.add_argument("--bc", type=float, default=44.4444, help="bunch crossing clock in MHz")
    c.add_argument("--tac", type=float, default=60.0, help="TAC slope in ns")
    c.add_argument("--force", action="store_true", help="replace an existing file")
    reading(c)
    c.set_defaults(run=make_preview)

    c = commands.add_parser("convert", help="run convertFile of vmm-sdat", formatter_class=argparse.RawDescriptionHelpFormatter,
                            epilog="names for --set, and their defaults:\n" + "\n".join(
                                f"  {s['name']:9} {s['label']} ({s['default'] if s['default'] != '' else 'none'})"
                                for s in prj.COMMON + prj.DETECTOR))
    c.add_argument("captures", nargs="+", metavar="capture", help="captures, or folders of runs of vmm-web "
                   "(every subrun is converted, into one folder for the run)")
    source = c.add_mutually_exclusive_group(required=True)
    source.add_argument("--project", help="project of the interface (.vmmreco.json)")
    source.add_argument("--geo", help="geometry file; the parameters have their defaults")
    c.add_argument("--set", action="append", metavar="name=value", help="change a parameter, for one detector with "
                   "detector.name=value; can be repeated")
    c.add_argument("--save", metavar="NAME.vmmreco.json", help="also write the result as a project")
    c.add_argument("-o", "--output", help='folder for the results (default: "reco" next to each capture)')
    c.add_argument("--dry-run", action="store_true", help="only print the commands")
    c.add_argument("--force", action="store_true", help="convert although the geometry has errors")
    c.set_defaults(run=convert)

    c = commands.add_parser("repair", help="copy a capture of vmm-web's old built-in recorder (packet size limit 0) "
                            "so that convertFile reads it")
    c.add_argument("capture")
    c.add_argument("output")
    c.add_argument("--force", action="store_true", help="replace an existing file")
    c.set_defaults(run=fix)

    c = commands.add_parser("results", help="numbers of converted files")
    c.add_argument("files", nargs="+", help="ROOT files, folders of conversions, or of the conversion of a whole run")
    c.add_argument("--fe55", action="store_true", help="also fit the argon escape peak at about half of the main peak")
    c.add_argument("--fit-range", type=_range, metavar="LOW,HIGH", help="ADC range for the fit of the main peak "
                   "(default: around the highest peak)")
    c.add_argument("--cells", type=int, default=8, help="cells in x and y of the gain map (default 8)")
    c.set_defaults(run=results)

    c = commands.add_parser("gui", help="open the interface")
    c.add_argument("capture", nargs="?")
    c.add_argument("--port", type=int, default=8090)
    c.add_argument("--window", action="store_true", help="window of its own instead of a browser tab")
    c.add_argument("--no-browser", action="store_true", help="only start the server")
    c.set_defaults(run=gui)
    return p


def main(argv=None) -> int:
    args = parser().parse_args(argv)
    try:
        return args.run(args)
    except (CaptureError, geo.GeometryError, prj.ProjectError, ConvertError, res.ResultError) as exc:
        print(f"vmmreco: {exc}", file=sys.stderr)
        return 1
    except OSError as exc:
        print(f"vmmreco: {exc}", file=sys.stderr)
        return 1


if __name__ == "__main__":
    sys.exit(main())
