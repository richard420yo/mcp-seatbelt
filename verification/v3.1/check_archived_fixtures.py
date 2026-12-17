"""Check exact archived v3 artifact filenames (Zenodo DOI 10.5281/zenodo.25101055).
Reports present/missing honestly; never invents a pass."""
import pathlib, sys
ARCHIVED = ["tqgm_dataguard_scientific_preprint.pdf","decoded_space_data_guard_v3_public_suite.zip","live_feeds_witness.jsonl","corroborated_buoys_witness.jsonl","corroborated_buoys.db"]
def main(root="."):
    root=pathlib.Path(root); missing=[]
    for name in ARCHIVED:
        ok=(root/name).is_file(); print(f"{'PRESENT' if ok else 'MISSING'} {name}")
        if not ok: missing.append(name)
    print(f"{len(ARCHIVED)-len(missing)}/{len(ARCHIVED)} archived artifacts present")
    return 0 if not missing else 1
if __name__=="__main__": sys.exit(main(sys.argv[1] if len(sys.argv)>1 else "."))
