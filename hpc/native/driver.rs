// SPDX-License-Identifier: Apache-2.0
// This driver shares the Rattle syntax tree with rattle-parse. Lower the
// common Rust dialect to a self-contained Rust crate, resolving .rt modules
// through the parsed ItemKind and preserving the spans of Rust-compatible items.
mod dialect {
    use super::{ItemKind, parse, parse_file};
    use std::io::Write;
    use std::path::Path;
    use std::process::{Command, Stdio};

    fn lower(path: &Path, root: bool, depth: usize) -> Result<String, String> {
        if depth > 32 || path.extension().and_then(|e| e.to_str()) != Some("rt") {
            return Err(format!("expected .rt module within depth limit: {}", path.display()));
        }
        let text = std::fs::read_to_string(path).map_err(|e| format!("{}: {e}", path.display()))?;
        let stats = parse(&text, false).map_err(|(pos, err)| format!("{}:{pos}: {err:?}", path.display()))?;
        eprintln!("parsed {} items={} bodies={} nodes={}", path.display(), stats.items, stats.bodies, stats.nodes);
        let file = parse_file(&text);
        let mut out = String::new();
        let mut dialect = !root;
        for idx in 0..file.items().len() {
            let item = file.items().element(idx);
            let span = item.span();
            let start = span.start() as usize;
            let src = &text[start..start + span.len() as usize];
            match item.kind() {
                ItemKind::InnerAttribute(attr) => {
                    if dialect || attr.name().as_str() != "dialect" ||
                        src.split_whitespace().collect::<String>() != "#![dialect(Rust)]" {
                        return Err(format!("unsupported crate attribute: {src}"));
                    }
                    dialect = true;
                }
                _ if !dialect => return Err("expected #![dialect(Rust)] before declarations".into()),
                ItemKind::Module { name, items: None } => {
                    let name = name.bare();
                    if !src.trim_end().ends_with(';') || !item.attributes().is_empty() {
                        return Err(format!("unsupported external module: {src}"));
                    }
                    let dir = path.parent().unwrap();
                    let dir = if root { dir.to_path_buf() } else { dir.join(path.file_stem().unwrap()) };
                    let body = lower(&dir.join(format!("{name}.rt")), false, depth + 1)?;
                    out.push_str(src.trim_end().strip_suffix(';').unwrap());
                    out.push_str(" {\n");
                    out.push_str(&body);
                    out.push_str("}\n");
                }
                ItemKind::Ghost { .. } | ItemKind::GhostUse(_) =>
                    return Err(format!("unsupported dialect item at byte {start}")),
                _ => { out.push_str(src); out.push('\n'); }
            }
        }
        if !dialect { return Err("missing Rust dialect".into()); }
        Ok(out)
    }

    pub fn run(args: &[String]) -> Result<(), String> {
        if args.len() != 3 || !matches!(args[0].as_str(), "staticlib" | "exe" | "lower") {
            return Err("usage: rattle-arm {staticlib|exe|lower} FILE.rt OUTPUT".into());
        }
        let src = lower(Path::new(&args[1]), true, 0)?;
        if args[0] == "lower" {
            return std::fs::write(&args[2], src).map_err(|e| e.to_string());
        }
        let kind = if args[0] == "staticlib" { "staticlib" } else { "bin" };
        let mut child = Command::new(std::env::var_os("RUSTC").unwrap_or_else(|| "rustc".into()))
            .args(["--edition=2021", "--crate-name", "rattle_dialect", "--crate-type", kind,
                   "-Copt-level=3", "-Ctarget-cpu=native", "-Coverflow-checks=yes", "-Cpanic=abort",
                   "-o", &args[2], "-"])
            .stdin(Stdio::piped()).spawn().map_err(|e| e.to_string())?;
        let written = child.stdin.take().unwrap().write_all(src.as_bytes());
        let status = child.wait().map_err(|e| e.to_string())?;
        if !status.success() { return Err(format!("rustc exited with {status}")); }
        written.map_err(|e| e.to_string())
    }
}

fn main() {
    if let Err(e) = dialect::run(&std::env::args().skip(1).collect::<Vec<_>>()) {
        eprintln!("rattle-arm: {e}");
        std::process::exit(1);
    }
}
