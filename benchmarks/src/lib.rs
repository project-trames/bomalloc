//! Workloads run with the chosen allocator installed for the whole program.
//! The application drivers only differ in their global allocator declaration.
#[cfg(feature = "extended")]
pub mod peers;
use serde_json::Value;
use std::collections::BTreeMap;
use std::fmt::Write;
use std::hint::black_box;
use std::sync::{Arc, Barrier, mpsc};
use std::thread;
use std::time::Instant;

const RECORDS: usize = 1024;

fn document() -> String {
    let mut json = String::from("[");
    for id in 0..RECORDS {
        if id != 0 {
            json.push(',');
        }
        write!(json,r#"{{"id":{id},"path":"src/module{}/entry{id}.rs","flags":[true,false],"stats":{{"size":{},"links":[{},{}]}}}}"#,id%73,id*31,id/2,id/3).unwrap();
    }
    json.push(']');
    json
}

fn json(input: &str, rounds: usize) -> (usize, u64) {
    let mut checksum = 0;
    for r in 0..rounds {
        let mut entries: Vec<Value> = serde_json::from_str(black_box(input)).unwrap();
        assert_eq!(entries.len(), RECORDS);
        for entry in &mut entries {
            entry["visible"] =
                Value::Bool((entry["id"].as_u64().unwrap() + r as u64).is_multiple_of(2));
        }
        let bytes = serde_json::to_vec(&entries).unwrap();
        checksum += black_box(bytes).len() as u64;
    }
    (RECORDS * rounds, checksum)
}

fn paths() -> Vec<String> {
    (0..8192)
        .map(|id| {
            format!(
                "src/pkg{}/mod{}/doc{}-item{}.rs",
                id % 83,
                id % 733,
                id % 1567,
                id
            )
        })
        .collect()
}

fn index(paths: &[String], rounds: usize) -> (usize, u64) {
    let mut checksum = 0;
    for _ in 0..rounds {
        let mut inverted = BTreeMap::<String, Vec<usize>>::new();
        for (id, path) in black_box(paths).iter().enumerate() {
            for token in path.split(['/', '-', '.']) {
                inverted.entry(token.to_owned()).or_default().push(id);
            }
        }
        assert_eq!(inverted["rs"].len(), paths.len());
        for ids in black_box(inverted).values() {
            checksum += ids.len() as u64 + ids[0] as u64;
        }
    }
    (paths.len() * rounds, checksum)
}

struct Node {
    id: u64,
    children: Option<(Box<Node>, Box<Node>)>,
}

impl Node {
    fn build(depth: usize, id: u64) -> Box<Self> {
        let children = (depth != 0).then(|| {
            (
                Self::build(depth - 1, 2 * id),
                Self::build(depth - 1, 2 * id + 1),
            )
        });
        Box::new(Self { id, children })
    }
    fn sum(&self) -> u64 {
        self.id + self.children.as_ref().map_or(0, |(l, r)| l.sum() + r.sum())
    }
}

fn tree(rounds: usize) -> (usize, u64) {
    const DEPTH: usize = 13;
    let mut checksum = 0;
    for _ in 0..rounds {
        let graph = black_box(Node::build(DEPTH, 1));
        checksum += graph.sum();
    }
    (((1 << (DEPTH + 1)) - 1) * rounds, checksum)
}

struct Message {
    key: String,
    data: Vec<u8>,
    shared: Arc<[u8]>,
}

fn messages(tx: Vec<mpsc::SyncSender<Vec<Message>>>, scale: usize) -> (usize, u64) {
    let sizes = [18, 35, 68, 144, 204, 550, 1500, 4096];
    let count = 1024 * scale;
    let workers = tx.len();
    for group in 0..count {
        for (worker, channel) in tx.iter().enumerate() {
            let id = group * workers + worker;
            let shared = Arc::<[u8]>::from([id as u8; 64]);
            let packet = (0..64)
                .map(|i| Message {
                    key: format!("batch/{id}/record/{i}"),
                    data: vec![(id + i) as u8; sizes[(id + i) % sizes.len()]],
                    shared: shared.clone(),
                })
                .collect();
            channel.send(packet).unwrap();
        }
    }
    (count * workers * 64, 0)
}

fn consume(rx: mpsc::Receiver<Vec<Message>>) -> (usize, u64) {
    let mut sum = 0;
    for packet in rx {
        for message in packet {
            sum += (message.key.len() + message.data.len()) as u64
                + u64::from(message.data[message.data.len() - 1])
                + u64::from(message.shared[0]);
        }
    }
    (0, sum)
}

struct Gate {
    ready: Barrier,
    start: Barrier,
    end: Barrier,
}

impl Gate {
    fn measure(&self, f: impl FnOnce() -> (usize, u64)) -> (usize, u64) {
        self.ready.wait();
        self.start.wait();
        let output = f();
        self.end.wait();
        output
    }
}

/// Run a deterministic allocation-heavy application and emit one JSON row.
pub fn application() {
    let args = std::env::args().collect::<Vec<_>>();
    assert_eq!(args.len(), 4);
    let case = args[1].as_str();
    let threads = args[2].parse::<usize>().unwrap();
    let scale = args[3].parse::<usize>().unwrap();
    assert!(threads > 0 && scale > 0);
    let doc = (case == "json").then(document);
    let paths = (case == "index").then(paths);
    let gate = &Gate {
        ready: Barrier::new(threads + 1),
        start: Barrier::new(threads + 1),
        end: Barrier::new(threads + 1),
    };
    thread::scope(|scope| {
        let mut handles = Vec::new();
        if case == "messages" {
            assert!(threads >= 2);
            let mut senders = Vec::new();
            for _ in 1..threads {
                let (tx, rx) = mpsc::sync_channel(8);
                senders.push(tx);
                handles.push(scope.spawn(move || gate.measure(move || consume(rx))));
            }
            handles.push(scope.spawn(move || gate.measure(move || messages(senders, scale))));
        } else {
            for _ in 0..threads {
                handles.push(scope.spawn(|| {
                    gate.measure(|| match case {
                        "json" => json(doc.as_deref().unwrap(), 12 * scale),
                        "index" => index(paths.as_deref().unwrap(), 3 * scale),
                        "tree" => tree(24 * scale),
                        _ => panic!("unknown application {case}"),
                    })
                }));
            }
        }
        gate.ready.wait();
        let begin = Instant::now();
        gate.start.wait();
        gate.end.wait();
        let elapsed_ns = begin.elapsed().as_nanos();
        let (operations, checksum) = handles
            .into_iter()
            .map(|h| h.join().unwrap())
            .fold((0, 0), |(n, a), (k, b)| (n + k, a + b));
        assert_ne!(checksum, 0);
        println!(
            r#"{{"operations":{operations},"elapsed_ns":{elapsed_ns},"checksum":{checksum}}}"#
        );
    });
}
