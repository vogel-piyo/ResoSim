"""`model/working_stat.py`・`model/final_stat.py` のフィールドから Rust の構造体（`src/fields.rs`）を作る。

フィールドを手で写すと名前の打ち間違いが起きるので、Python の dataclass から生成する。
`WorkingStat`/`FinalStat` のフィールドを足したら、`native/` で `python gen_fields.py` を回す。
"""

import dataclasses
import os
import sys

HERE = os.path.dirname(os.path.abspath(__file__))
sys.path.insert(0, os.path.join(HERE, "..", "src", "ResoSim"))

from model.final_stat import FinalStat   # noqa: E402
from model.working_stat import WorkingStat   # noqa: E402


def default_of(field):
    if field.default is not dataclasses.MISSING:
        return float(field.default)
    return 0.0


def rust_struct(cls, skip):
    fields = [f for f in dataclasses.fields(cls) if f.name not in skip]
    lines = ["#[derive(Clone, Copy, Debug)]", f"pub struct {cls.__name__} {{"]
    for field in fields:
        kind = "bool" if field.type is bool else "f64"
        lines.append(f"    pub {field.name}: {kind},")
    lines.append("}")
    lines.append("")
    lines.append(f"impl Default for {cls.__name__} {{")
    lines.append("    fn default() -> Self {")
    lines.append("        Self {")
    for field in fields:
        value = "false" if field.type is bool else f"{default_of(field)!r}_f64"
        lines.append(f"            {field.name}: {value},")
    lines.append("        }")
    lines.append("    }")
    lines.append("}")
    numeric = [f for f in fields if f.type is not bool]
    lines.append("")
    lines.append(f"impl {cls.__name__} {{")
    lines.append("    /// フィールドの名前 → 番号（`field_mut` に渡す）")
    lines.append("    pub fn field_index(name: &str) -> Option<usize> {")
    lines.append("        match name {")
    for i, field in enumerate(numeric):
        lines.append(f'            "{field.name}" => Some({i}),')
    lines.append("            _ => None,")
    lines.append("        }")
    lines.append("    }")
    lines.append("    pub fn field_mut(&mut self, index: usize) -> &mut f64 {")
    lines.append("        match index {")
    for i, field in enumerate(numeric):
        lines.append(f"            {i} => &mut self.{field.name},")
    lines.append('            _ => panic!("unknown field"),')
    lines.append("        }")
    lines.append("    }")
    lines.append("}")
    return "\n".join(lines)


def main():
    out = [
        "// 生成したファイル（native/gen_fields.py）。手で書き換えないこと",
        "#![allow(dead_code)]",
        "",
        rust_struct(WorkingStat, skip=()),
        "",
        rust_struct(FinalStat, skip=("crit_excess_to_dmg_crit", "general_attack_speed_to", "primary_rate_additions")),
        "",
    ]
    path = os.path.join(HERE, "src", "fields.rs")
    with open(path, "w", encoding="utf-8", newline="\n") as f:
        f.write("\n".join(out))
    print(f"wrote {path}")


if __name__ == "__main__":
    main()
