from __future__ import annotations

from pathlib import Path

import verify_checksums as vc


def test_checksums_verify(root):
    import verify_checksums

    assert verify_checksums.verify(root) == 0


def test_checksum_file_has_no_duplicates(root):
    text = (root / "reproducibility" / "checksums.sha256").read_text(encoding="utf-8")
    lines = [line for line in text.splitlines() if line.strip()]
    paths = [line.split(None, 1)[1] for line in lines]
    assert len(paths) == len(set(paths))
    assert len(lines) >= 25


def test_frozen_frame_hash_is_recorded(root):
    summary = (root / "data" / "frame_summary.json").read_text(encoding="utf-8")
    assert "4650ce1b67df80bdeb1691b883a36f5bda540efd1dad20da652660f216f705a0" in summary
    assert "46a58fe017577d9e15c22e6bef198fdff526b511ff7897519b6a0e91542cdd72" in summary


def test_checksums_cover_pilot_and_frame(root):
    text = (root / "reproducibility" / "checksums.sha256").read_text(encoding="utf-8")
    assert "data/citation_frame_2666.csv" in text
    assert "pilot/pilot_coding_table.csv" in text
    assert "manuscript/paper.md" in text


# --- coverage guard for generated tables and figure CSVs (issue #24) ---

BASE = "manuscript/tables/base.md"
EXTRA = "manuscript/tables/extra.md"
COVERED_MSG = "COVERED_FILES"
MANIFEST_MSG = "checksums.sha256"


def _mini_repo(tmp_path: Path, extra_in_covered: bool, extra_in_manifest: bool):
    """Build a small repo under tmp_path with real files and real digests."""
    files = {
        BASE: "base table\n",
        EXTRA: "extra table\n",
        "manuscript/figures/fig1.csv": "x,y\n1,2\n",
        "manuscript/figures/fig1.svg": "<svg/>\n",
        "manuscript/figures/print/fig1.pdf": "%PDF print artifact\n",
        "analysis/pilot_results.json": '{"generated_at": "2026-12-16T00:00:00"}\n',
    }
    for relative, text in files.items():
        path = tmp_path / relative
        path.parent.mkdir(parents=True, exist_ok=True)
        path.write_text(text, encoding="utf-8", newline="\n")
    covered = [BASE, "manuscript/figures/fig1.csv"]
    if extra_in_covered:
        covered.append(EXTRA)
    in_manifest = [BASE, "manuscript/figures/fig1.csv"]
    if extra_in_manifest:
        in_manifest.append(EXTRA)
    manifest = {r: vc.sha256_file(tmp_path / r) for r in in_manifest}
    target = tmp_path / "reproducibility" / "checksums.sha256"
    target.parent.mkdir(parents=True, exist_ok=True)
    target.write_text(vc.format_checksums(manifest), encoding="utf-8", newline="\n")
    return covered, target


def test_state1_extra_in_neither_list_passes_verify_but_fails_coverage(tmp_path, monkeypatch):
    covered, target = _mini_repo(tmp_path, extra_in_covered=False, extra_in_manifest=False)
    monkeypatch.setattr(vc, "COVERED_FILES", covered)
    # The existing check only diffs the manifest against COVERED_FILES, so it cannot see this file.
    assert vc.verify(tmp_path, target) == 0
    problems = vc.check_coverage(tmp_path, target=target)
    assert len(problems) == 1
    assert EXTRA in problems[0]
    assert COVERED_MSG in problems[0] and MANIFEST_MSG in problems[0]


def test_state2_extra_only_in_covered_files(tmp_path, monkeypatch):
    covered, target = _mini_repo(tmp_path, extra_in_covered=True, extra_in_manifest=False)
    monkeypatch.setattr(vc, "COVERED_FILES", covered)
    assert vc.verify(tmp_path, target) == 1
    problems = vc.check_coverage(tmp_path, target=target)
    assert len(problems) == 1
    assert EXTRA in problems[0] and MANIFEST_MSG in problems[0]
    assert COVERED_MSG not in problems[0]


def test_state3_extra_only_in_manifest(tmp_path, monkeypatch, capsys):
    covered, target = _mini_repo(tmp_path, extra_in_covered=False, extra_in_manifest=True)
    monkeypatch.setattr(vc, "COVERED_FILES", covered)
    assert vc.verify(tmp_path, target) == 1
    # A real file with a valid digest reaches the EXTRA branch, not MISSING.
    out = capsys.readouterr().out
    assert f"EXTRA     {EXTRA}" in out
    assert "MISSING" not in out
    problems = vc.check_coverage(tmp_path, target=target)
    assert len(problems) == 1
    assert EXTRA in problems[0] and COVERED_MSG in problems[0]
    assert MANIFEST_MSG not in problems[0]


def test_state4_extra_in_both_lists_passes(tmp_path, monkeypatch):
    covered, target = _mini_repo(tmp_path, extra_in_covered=True, extra_in_manifest=True)
    monkeypatch.setattr(vc, "COVERED_FILES", covered)
    assert vc.verify(tmp_path, target) == 0
    assert vc.check_coverage(tmp_path, target=target) == []


def test_removing_a_covered_table_from_one_list_fails(tmp_path, monkeypatch):
    covered, target = _mini_repo(tmp_path, extra_in_covered=True, extra_in_manifest=True)
    # Drop BASE from COVERED_FILES only: the manifest still lists it.
    monkeypatch.setattr(vc, "COVERED_FILES", [c for c in covered if c != BASE])
    problems = vc.check_coverage(tmp_path, target=target)
    assert len(problems) == 1 and BASE in problems[0] and COVERED_MSG in problems[0]
    # Drop BASE from the manifest only.
    monkeypatch.setattr(vc, "COVERED_FILES", covered)
    manifest = vc.parse_checksums(target.read_text(encoding="utf-8"))
    del manifest[BASE]
    target.write_text(vc.format_checksums(manifest), encoding="utf-8", newline="\n")
    problems = vc.check_coverage(tmp_path, target=target)
    assert len(problems) == 1 and BASE in problems[0] and MANIFEST_MSG in problems[0]


def test_scan_ignores_svgs_print_pdfs_and_pilot_results(tmp_path):
    _mini_repo(tmp_path, extra_in_covered=True, extra_in_manifest=True)
    scanned = vc.generated_files(tmp_path)
    assert scanned == sorted([BASE, EXTRA, "manuscript/figures/fig1.csv"])
    assert not any(r.endswith((".svg", ".pdf")) or "pilot_results" in r for r in scanned)


def test_every_generated_table_and_figure_csv_is_covered(root):
    scanned = vc.generated_files(root)
    assert scanned, "no generated tables or figure CSVs found; the scan patterns are wrong"
    assert vc.check_coverage(root) == []
    assert "analysis/pilot_results.json" not in vc.COVERED_FILES
    assert not any("human_coding" in r for r in vc.COVERED_FILES)


def test_live_run_does_not_modify_the_manifest_or_hashes(root):
    before = vc.sha256_file(vc.CHECKSUM_FILE)
    assert vc.verify(root) == 0
    assert vc.check_coverage(root) == []
    assert vc.sha256_file(vc.CHECKSUM_FILE) == before
