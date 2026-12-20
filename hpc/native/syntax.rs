// SPDX-License-Identifier: Apache-2.0
// Host support appended to compiler/syntax/src/lib.rt after contract erasure.
extern crate self as base;
extern crate self as limits;
mod base_name;
mod base_source;
mod base_span;
pub use base_name::Name;
pub use base_source::SourceFile;
pub use base_span::Span;
#[allow(dead_code)]
trait Model {}

// Portable scalar implementation of the byte comparisons used by the
// parser's two scanning modules. Lane i contributes bit i of the mask.
mod lanes {
    #[allow(non_camel_case_types)]
    #[derive(Clone, Copy)]
    pub struct u8x32([u8; 32]);
    impl u8x32 {
        pub fn from_slice(s: &[u8]) -> Self { Self(s[..32].try_into().unwrap()) }
        pub fn splat(byte: u8) -> Self { Self([byte; 32]) }
        fn mask(self, rhs: Self, test: fn(u8, u8) -> bool) -> u32 {
            let mut result = 0u32;
            for i in 0..32 {
                result |= (test(self.0[i], rhs.0[i]) as u32) << i;
            }
            result
        }
        pub fn simd_eq(self, rhs: Self) -> u32 { self.mask(rhs, |x, y| x == y) }
        pub fn simd_ne(self, rhs: Self) -> u32 { self.mask(rhs, |x, y| x != y) }
        pub fn simd_lt(self, rhs: Self) -> u32 { self.mask(rhs, |x, y| x < y) }
    }
    pub trait FirstSet {
        fn first_set(self) -> Option<usize>;
    }
    impl FirstSet for u32 {
        fn first_set(self) -> Option<usize> {
            (self != 0).then_some(self.trailing_zeros() as usize)
        }
    }
}

#[derive(Default)]
struct Stats {
    nodes: usize,
    bodies: usize,
    items: usize,
}

// A tree can be large. Allow a downstream reader to close the pipe early.
fn line(args: std::fmt::Arguments<'_>) {
    use std::io::{self, Write};
    if let Err(e) = writeln!(io::stdout().lock(), "{args}") {
        if e.kind() == io::ErrorKind::BrokenPipe { std::process::exit(0); }
        eprintln!("cannot write parser output: {e}");
        std::process::exit(1);
    }
}

fn walk(root: AnyNode<'_>, offset: usize, stats: &mut Stats, dump: bool) {
    let mut pending = vec![(root, 0)];
    while let Some((node, depth)) = pending.pop() {
        stats.nodes += 1;
        if dump {
            let span = node.span();
            line(format_args!("NODE {} {} {} {:?} {:?}", depth, offset + span.start() as usize,
                              span.len(), node.form(), node.token()));
        }
        let children = node.children();
        for i in (0..children.len()).rev() {
            pending.push((children.element(i), depth + 1));
        }
    }
}

fn parse(text: &str, dump: bool) -> Result<Stats, (usize, Error)> {
    let mut stats = Stats::default();
    let mut scratch = Scratch::new();
    let mut pieces = vec![(0, text.len())];
    while let Some((offset, size)) = pieces.pop() {
        let file = parse_file(&text[offset..offset + size]);
        if let Some(&(span, error)) = file.errors().first() {
            return Err((offset + span.start() as usize, error));
        }
        walk(file.root(), offset, &mut stats, dump);
        for inner in file.items_in_constants() {
            pieces.push((offset + inner.start() as usize, inner.len() as usize));
        }
        let mut items = Walk::new(file.items(), ());
        while let Some(item) = items.next() {
            stats.items += 1;
            match item.kind() {
                ItemKind::Impl(i) => items.enter(i.members(), ()),
                ItemKind::Trait(t) => items.enter(t.members(), ()),
                ItemKind::Module { items: Some(children), .. } |
                ItemKind::Extern { items: children, .. } => items.enter(children, ()),
                ItemKind::Function(f) => {
                    let Some(body) = f.body() else { continue };
                    let base = offset + body.span().start() as usize;
                    let tree = parse_body_text(body, &mut scratch)
                        .map_err(|(span, e)| (base + span.start() as usize, e))?;
                    stats.bodies += 1;
                    walk(tree.root(), base, &mut stats, dump);
                    for inner in tree.items() {
                        let span = inner.span();
                        pieces.push((base + span.start() as usize, span.len() as usize));
                    }
                    tree.recycle(&mut scratch);
                }
                _ => {}
            }
        }
    }
    Ok(stats)
}

fn main() {
    let mut files = std::env::args().skip(1).peekable();
    let dump = files.peek().is_some_and(|a| a == "--tree");
    if dump { files.next(); }
    if files.peek().is_none() {
        eprintln!("usage: rattle-parse [--tree] FILE.rt ...");
        std::process::exit(2);
    }
    let mut failed = false;
    for path in files {
        let text = match std::fs::read_to_string(&path) {
            Ok(t) => t,
            Err(error) => {
                eprintln!("{path}: {error}");
                failed = true;
                continue;
            }
        };
        match parse(&text, dump) {
            Ok(s) => line(format_args!("PARSE {} items={} bodies={} nodes={} bytes={}",
                                       path, s.items, s.bodies, s.nodes, text.len())),
            Err((offset, error)) => {
                eprintln!("{path}: byte {offset}: {error:?}");
                failed = true;
            }
        }
    }
    if failed { std::process::exit(1); }
}

#[cfg(test)]
mod tests {
    use super::*;

    #[test]
    fn accepts_contracts_and_nested_items() {
        let s = parse(r#"
            unsafe extern "C" { fn imported(x: usize); }
            mod m {
                fn f() -> u32 ensures { result ≡ 7 } { fn g() -> u32 { 7 } g() }
            }
        "#, false).unwrap();
        assert_eq!(s.bodies, 2);
    }

    #[test]
    fn checks_deferred_bodies() {
        for text in [
            "fn f() { let x = ; }",
            "impl S { fn f() { let x = ; } }",
            "fn f() { fn g() { let x = ; } }",
            "const N: u32 = { fn g() { let x = ; } 0 };",
        ] {
            assert_eq!(parse(text, false).err(), Some((text.find(';').unwrap(),
                                                        Error::ExpectedExpression)));
        }
    }
}
