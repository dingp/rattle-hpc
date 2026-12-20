// SPDX-License-Identifier: Apache-2.0
//! Native host for the fork's three scalar A64 selectors. Read trusted Mid
//! from the x86 Rattle frontend and reconstruct only the fields used by the
//! selectors. The dump lacks some metadata, so require the audited digests.
//! This is not a Rattle source parser, verifier or general compiler runtime.

use std::io::Write;
use std::process::{Command, Stdio};
use std::str::{FromStr, SplitAsciiWhitespace};

// The selector imports these as distinct Rattle crates. Their data types
// share one namespace here, preserving the original selector modules verbatim.
extern crate self as ids;
extern crate self as machine;
extern crate self as mid;
extern crate self as o3_graph;
extern crate self as object;

include!("schemas.rs");
include!("manifest.rs");
mod a64;

#[derive(Clone, Copy)]
pub struct ItemId(u64);
impl ItemId {
    fn to_bits(self) -> u64 { self.0 }
}

#[derive(Clone, Copy)]
pub enum Symbol {
    Function(ItemId),
    Static(ItemId),
}

// Only the operation names present in our reachable benchmark functions.
macro_rules! opcode {
    ($word:expr, $kind:ident, $($name:ident),+) => {
        match $word {
            $(stringify!($name) => $kind::$name,)+
            bad => panic!("unsupported {} {}", stringify!($kind), bad),
        }
    };
}

struct Fields<'a>(SplitAsciiWhitespace<'a>);

// The selector only reads the number of classes and signature words.
// The original x86 register classes and physical ABI locations are unused.
fn graph<'a>(mut head: Fields<'a>, lines: impl Iterator<Item = &'a str>) -> Graph {
    let slots: usize = head.num();
    let area = head.num();
    let results: Vec<Reg> = head.0.map(|s| Reg { id: s.parse().unwrap() }).collect();
    let parameters = Run { first: 0, len: results.len() as u32 };
    let mut g = Graph {
        classes: vec![Class::Int; slots], area, parameters, results,
        cases: vec![], operands: vec![], instructions: vec![], blocks: vec![],
        callees: vec![], symbols: vec![], locations: vec![],
    };
    let mut start = None;
    for row in lines {
        let mut f = Fields(row.split_ascii_whitespace());
        let op = f.word();
        match op {
            "callee" => {
                assert_eq!(f.num::<usize>(), g.callees.len());
                let id = ItemId(f.word().strip_prefix('f').unwrap().parse().unwrap());
                g.callees.push(Callee {
                    target: Target::Symbol(Symbol::Function(id)),
                    parameters: Run { first: 0, len: f.num() },
                    results: Run { first: 0, len: f.num() },
                    leaves: false,
                });
            }
            "symbol" => {
                assert_eq!(f.num::<usize>(), g.symbols.len() + 1);
                let id = ItemId(f.word().strip_prefix('s').unwrap().parse().unwrap());
                g.symbols.push(Symbol::Static(id));
            }
            "block" => {
                assert_eq!(f.num::<usize>(), g.blocks.len());
                assert!(start.replace(g.instructions.len() as u32).is_none());
            }
            "Jump" | "Branch" | "Return" | "Stuck" => {
                let first = start.take().unwrap();
                let insts = Run { first, len: g.instructions.len() as u32 - first };
                let term = match op {
                    "Jump" => Term::Jump { to: f.label() },
                    "Branch" => Term::Branch { yes: f.label(), no: f.label(), test: f.test() },
                    "Return" => {
                        let values = Run { first: g.operands.len() as u32, len: g.callees[0].results.len };
                        for _ in 0..values.len { g.operands.push(f.operand()); }
                        Term::Return { values }
                    }
                    _ => Term::Stuck,
                };
                g.blocks.push(Block { insts, term });
            }
            _ => {
                assert!(start.is_some());
                let inst = f.instruction(op, &mut g);
                g.instructions.push(inst);
            }
        }
        assert!(f.0.next().is_none(), "unexpected fields in {row}");
    }
    assert!(start.is_none() && !g.blocks.is_empty());
    assert_eq!(g.callees[0].parameters.len, g.parameters.len);
    g
}

impl<'a> Fields<'a> {
    fn word(&mut self) -> &'a str { self.0.next().expect("missing field") }
    fn num<T: FromStr>(&mut self) -> T { self.word().parse().ok().expect("invalid number") }
    fn reg(&mut self) -> Reg { Reg { id: self.num() } }
    fn label(&mut self) -> Label { Label { id: self.num() } }
    fn operand(&mut self) -> Operand {
        let (kind, id) = self.word().split_at(1);
        match kind {
            "r" => Operand::Reg { reg: Reg { id: id.parse().unwrap() } },
            "i" => Operand::Imm { bits: id.parse().unwrap() },
            _ => panic!("invalid operand"),
        }
    }
    fn width(&mut self) -> Width {
        match self.word() {
            "8" => Width::W8, "16" => Width::W16, "32" => Width::W32,
            "64" => Width::W64, _ => panic!("invalid width"),
        }
    }
    fn size(&mut self) -> Size {
        match self.word() {
            "32" => Size::S32, "64" => Size::S64, _ => panic!("invalid size"),
        }
    }
    fn float(&mut self) -> Float {
        match self.word() {
            "32" => Float::F32, "64" => Float::F64, _ => panic!("invalid float"),
        }
    }
    fn address(&mut self) -> Addr {
        let base = match self.word() {
            "-1" => Base::Area,
            n => Base::Reg { reg: Reg { id: n.parse().unwrap() } },
        };
        let index = self.word();
        let scale = match self.word() {
            "1" => Scale::X1, "2" => Scale::X2,
            "4" => Scale::X4, "8" => Scale::X8, _ => panic!("invalid scale"),
        };
        let index = match index {
            "-1" => Index::None,
            n => Index::Scaled { reg: Reg { id: n.parse().unwrap() }, scale },
        };
        Addr { base, index, disp: self.num() }
    }
    fn test(&mut self) -> Test {
        match self.word() {
            "Int" => Test::Int {
                cond: opcode!(self.word(), Cond, Eq, Ne, Ult, Ule, Ugt, Uge),
                w: self.width(), lhs: self.operand(), rhs: self.operand(),
            },
            "Float" => Test::Float {
                cond: opcode!(self.word(), FloatCond, Eq, Ne, Lt, Le),
                f: self.float(), lhs: self.reg(), rhs: self.reg(),
            },
            _ => panic!("invalid test"),
        }
    }
    fn instruction(&mut self, tag: &str, g: &mut Graph) -> Inst {
        match tag {
            "Nop" => Inst::Nop,
            "Move" => Inst::Move { dst: self.reg(), src: self.operand() },
            "Bin" => Inst::Bin {
                op: opcode!(self.word(), BinOp, Add, Sub, Mul, MulHigh, And, Or, Xor, Shr),
                s: self.size(), dst: self.reg(), lhs: self.operand(), rhs: self.operand(),
            },
            "Div" => Inst::Div {
                op: opcode!(self.word(), DivOp, Div, Rem),
                s: self.size(), dst: self.reg(), lhs: self.operand(), rhs: self.operand(),
            },
            "Un" => Inst::Un {
                op: opcode!(self.word(), UnOp, Not),
                s: self.size(), dst: self.reg(), src: self.reg(),
            },
            "Zext" => Inst::Zext { from: self.width(), dst: self.reg(), src: self.reg() },
            "AssumeIs" => Inst::AssumeIs { dst: self.reg(), src: self.reg(), bits: self.num() },
            "Set" => Inst::Set { dst: self.reg(), test: self.test() },
            "Select" => Inst::Select {
                dst: self.reg(), yes: self.operand(), no: self.operand(), test: self.test(),
            },
            "Lea" => Inst::Lea { dst: self.reg(), addr: self.address() },
            "Load" => Inst::Load { w: self.width(), dst: self.reg(), addr: self.address() },
            "Store" => Inst::Store { w: self.width(), addr: self.address(), src: self.operand() },
            "FloatBin" => Inst::FloatBin {
                op: opcode!(self.word(), FloatOp, Add, Sub, Mul, Div),
                f: self.float(), dst: self.reg(), lhs: self.reg(), rhs: self.reg(),
            },
            "FloatToInt" => Inst::FloatToInt {
                f: self.float(), s: self.size(), dst: self.reg(), src: self.reg(),
            },
            "IntToFloat" => Inst::IntToFloat {
                f: self.float(), s: self.size(), dst: self.reg(), src: self.reg(),
            },
            "Pick" => Inst::Lanes {
                w: self.width(), op: LaneOp::Pick { low: self.num(), high: self.num() },
                dst: self.reg(), lhs: self.operand(), rhs: self.operand(),
            },
            "Havoc" => Inst::Havoc { dst: self.reg() },
            "Address" => Inst::Address { dst: self.reg(), at: self.num() },
            // All 14 Bulk rows come from HPL copy_nonoverlapping. Rebuild
            // their omitted promises per optimizing/lowering/src/place/bulk.rt.
            "Bulk" => Inst::Bulk {
                dst: self.reg(), src: self.reg(), len: self.reg(),
                within: Lengths { work: Work::Up, least: 0, most: u64::MAX / 2 },
            },
            "Call" => {
                let callee = FnId { id: self.num() };
                let args = Run { first: g.operands.len() as u32, len: self.num() };
                for _ in 0..args.len { g.operands.push(self.operand()); }
                let results = Run { first: g.results.len() as u32, len: self.num() };
                for _ in 0..results.len { g.results.push(self.reg()); }
                let target = g.callees[callee.id as usize];
                assert_eq!(args.len, target.parameters.len);
                assert_eq!(results.len, target.results.len);
                Inst::Call { callee, args, results }
            }
            _ => panic!("unsupported instruction {tag}"),
        }
    }
}

// Check the same bytes we parse. No dependency on the path, current working
// directory, or any pre-generated assembly. GNU sha256sum is required.
fn check_digest(data: &[u8], expected: &str) -> Result<(), Box<dyn std::error::Error>> {
    let mut child = Command::new("sha256sum")
        .stdin(Stdio::piped()).stdout(Stdio::piped()).spawn()?;
    child.stdin.take().unwrap().write_all(data)?;
    let result = child.wait_with_output()?;
    if !result.status.success() || result.stdout != format!("{expected}  -\n").as_bytes() {
        return Err("input does not match the reviewed Mid for this program".into());
    }
    Ok(())
}

fn main() -> Result<(), Box<dyn std::error::Error>> {
    let args: Vec<_> = std::env::args().collect();
    if args.len() != 4 || !matches!(args[3].as_str(), "stack" | "pinned" | "local") {
        return Err("usage: rattle-mid PROGRAM PATH.mid stack|pinned|local".into());
    }
    let (digest, expected) = input(&args[1]).ok_or("unknown program")?;
    let data = std::fs::read(&args[2])?;
    check_digest(&data, digest)?;
    let mut lines = std::str::from_utf8(&data)?.lines();
    let mut remaining = expected.to_vec();
    let mut assembly = String::from(".text\n");
    while let Some(line) = lines.next() {
        if line.starts_with("name ") { continue; }
        let mut head = Fields(line.strip_prefix("func ").ok_or("expected function")?.split_ascii_whitespace());
        let id: u64 = head.num();
        let body = lines.by_ref().take_while(|line| *line != "end");
        if let Some(index) = remaining.iter().position(|&n| n == id) {
            remaining.swap_remove(index);
            let g = graph(head, body);
            let mut output = String::new();
            a64::append(&mut output, &g, id);
            let marker = format!("asm {} {id}\n", args[3]);
            let (_, tail) = output.split_once(&marker).ok_or("missing assembly variant")?;
            let (text, _) = tail.split_once("endasm\n").ok_or("unterminated assembly")?;
            if text.contains(".error") { return Err("unsupported A64 instruction".into()); }
            assembly.push_str(text);
        } else {
            // The archive also includes unreachable standard-library functions.
            body.for_each(drop);
        }
    }
    if !remaining.is_empty() { return Err("missing reachable function".into()); }
    assembly.push_str(".section .note.GNU-stack,\"\",@progbits\n");
    std::io::stdout().write_all(assembly.as_bytes())?;
    Ok(())
}
