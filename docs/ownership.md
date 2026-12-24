# Ownership and reclamation

## Segment directory

Each arena owns intrusive chains of segments. The fixed shard count limits
concurrent visitors, not the number of segments. A slow path attempts each
shard once and skips a busy one. A successful acquire on the visitor bit
excludes other visitors to that chain until the release store. The visitor
alone updates the page map, activates a slice, reclaims a released lease, or
unlinks a segment. The visitor never calls the source while holding that bit.

A new segment starts with a self link. Its publisher swaps it into the head,
then publishes the returned predecessor through the link with release
ordering. Visitors stop at an unfinished self link. A concurrent prepend
can defeat removal of the old head. In that case the collector leaves it
linked and continues. There is a single remover per shard, and a publisher
never dereferences the predecessor. Detached empty segments are returned to
the source after dropping the visitor guard.

Directory traversal is linear in the segments visited. Lookup of a pooled
object's segment uses a mask preserving pointer provenance. The two
operations have different costs.

## Slice ownership

The visitor holds the right to assign free territory. Transferring this right
does not transfer a leased slice. One local holds at most one lease per
class. The local mutates the bump cursor, free list and outstanding count
without atomics. It drops a full lease on refill, and gives up every lease
on flush or drop. An unleased nonempty slice retains its class. A visitor
may adopt it after observing the release of its lease bit with acquire
ordering. A matching lease, not a thread ID, identifies a local return.

A remote producer writes a link into its exclusively owned block and
performs a release CAS on the slice inbox. It never dereferences the old
head. After a failed CAS it rewrites its own link and retries. The single
consumer detaches a complete list by acquire exchange. All producers pin
the same segment through their outstanding blocks. Even if a head address
returns, the producer only links to the current head within that allocation.
It never attempts to restore a previously observed successor.

An object in flight or in the inbox still counts as outstanding. Only the
consumer subtracts a published object, after acquiring it. A producer makes
no access after successful publication. Reclassification requires an unleased
slice with zero outstanding objects. Before parking, flush the local so a
different visitor can finish draining later arrivals. A suspended local
without a flush retains its leases.

## Page runs and direct requests

A page return sets bits with release RMWs. Each word can be consumed as
soon as it is published. Unpublished pages still pin the segment. The
visitor clears acquired returns in the page map and recomputes affected
slice occupancy. Slab pages never use this return path.

The segment is empty only when its header is the sole occupied slice.
An empty leased slice still occupies space. Once detached, a segment
can be returned without touching its header again. The arena also clears
pooled backing on exclusive destruction. Direct requests bypass the
directory. Release them with their exact pointer and layout before drop.

The source must provide one contiguous Rust allocation per successful
request. Kernel integrations must separately handle reentrancy, execution
context exclusion, frame lifetime, and page table or device pins. The
allocator does not infer physical ownership from a virtual address.

## Verification boundaries

`tests/loom.rs` compiles the same `src/protocol.rs` as the allocator with
Loom atomics. It explores two producers and one drain, a reused
inbox head, final release racing a handoff, concurrent lease drops in the
same word, page returns sharing a word, and a prepend racing removal.
It uses opaque node identities and tracked cells. It does not simulate a
whole arena, the source, or the platform's memory manager.

The native and Miri integration tests exercise the real pointer paths.
For local verification with a nightly toolchain and Miri installed:

```sh
cargo test --locked --release --test loom
MIRIFLAGS=-Zmiri-strict-provenance cargo miri test --locked --test concurrent --test behavior --test reuse
```
