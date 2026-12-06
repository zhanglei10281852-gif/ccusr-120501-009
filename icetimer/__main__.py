"""命令行入口。

    python -m icetimer summary  --fixtures fixtures
    python -m icetimer plan     --choice when_reference_south
    python -m icetimer segment  48
    python -m icetimer appeal
    python -m icetimer card59
"""
from __future__ import annotations

import argparse
import json

from .scenario import CHOICES, compare, reference_fits_both
from .service import DEFAULT_CHOICE, TimingService


def _print(obj) -> None:
    print(json.dumps(obj, ensure_ascii=False, indent=2, default=str))


def main(argv=None) -> None:
    parser = argparse.ArgumentParser(prog="icetimer")
    parser.add_argument("--fixtures", default="fixtures")
    sub = parser.add_subparsers(dest="cmd", required=True)
    sub.add_parser("summary")
    p_plan = sub.add_parser("plan")
    p_plan.add_argument("--choice", choices=CHOICES, default=DEFAULT_CHOICE)
    p_seg = sub.add_parser("segment")
    p_seg.add_argument("run", type=int)
    p_seg.add_argument("--choice", choices=CHOICES, default=DEFAULT_CHOICE)
    sub.add_parser("appeal")
    sub.add_parser("card59")
    args = parser.parse_args(argv)

    service = TimingService(args.fixtures)
    counts = service.ingest_all_native()

    if args.cmd == "summary":
        _print({
            "入库": counts,
            "热身": len(service.warmups()),
            "正式出发": len(service.official_starts()),
            "实际过线": len(service.crossings()),
            "看台帧": service.spectator_frames(),
            "参考装置一次容两向": reference_fits_both(service.preamble),
        })
    elif args.cmd == "plan":
        plan = service.plan(args.choice)
        other = "when_reference_south" if args.choice == "when_reference_north" \
            else "when_reference_north"
        _print({
            "安排": plan.choice,
            "部署窗口": plan.deployment.as_list(),
            "完整证据组": plan.verified_run,
            "问题": plan.problems(service.preamble),
            "分段": {r: pr.result.as_dict() for r, pr in plan.runs.items()},
            "与另一套差异": compare(plan, service.plan(other)),
        })
    elif args.cmd == "segment":
        _print(service.segment(args.run, args.choice).as_dict())
    elif args.cmd == "appeal":
        _print(service.file_appeal().as_dict())
    elif args.cmd == "card59":
        card = service.next_round_card()
        _print({"run": card.run, "split": card.split.as_list(),
                "frame": card.frame_id, "mode": int(card.mode),
                "hex": card.encode().hex()})


if __name__ == "__main__":
    main()
