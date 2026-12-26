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

An optional growth hint keeps one exhausted lease on the final slice
until the refill finds storage or fails. The source sees two distinct
segments outside every directory guard. The exhausted lease pins the
previous mapping during a residency query. Its bytes may be in use by
other threads. The new segment belongs exclusively to the caller and
has no initialized header yet. The hook may advise the fresh mapping.
It has no right to read, write, unmap or retain the previous one.
Returning false always permits normal allocation. Failure drops the
lease before the pressure retry.

An accepted hint increments a depth byte initialized before publishing
the new segment. The source sets a maximum depth. A segment acquired
without an accepted hint starts at zero. Depth follows the origin of
each mapping, irrespective of which worker later acquires a lease on it.
It does not participate in lifetime or concurrency decisions. Page runs
and explicitly tagged growth skip the hint. Sources default to a zero
limit, so they drop the exhausted lease before searching as usual.

Directory traversal is linear in the segments visited. Lookup of a pooled
object's segment uses a mask preserving pointer provenance. The two
operations have different costs.

### Skipping full chains

For runs of at least 16 pages with unit page alignment and no domain
filter, a shard remembers one unsuccessful search. A machine word in
the shard's existing padding stores the first segment number covered and
the attempted length. The number is only compared with addresses obtained
from the chain. It is never converted into a pointer. A prepend leaves
the covered suffix intact, so the visitor only has to check the new prefix
for the same or a larger request. Collection clears the word before any
unlink or possible reuse of a segment number. A pressure retry therefore
searches again after collection.

An unfinished link, outstanding advice or a remaining small-object slab
prevents recording a new bound. A slab already present could later free
its pages without a page-return notification. Slabs created after the
search can only occupy space already considered free. Returning that space
cannot improve on the recorded bound without an intervening page return.
Short runs, stricter alignments and domain filters use the ordinary walk.

Every return of pages captures the home shard while the run is pinned,
publishes the bits, then invalidates the hint through the stable directory.
This includes a resize tail, a split owner and a buffered return on flush
or drop. A release exchange to zero joins the release sequences of other
producers. The sole visitor arms a dirty word by exchanging it for one
with acquire ordering before reading the page maps. Only that visitor
can leave the dirty state. A return during the walk therefore either
cancels the compare-and-exchange recording a miss or clears the newly
recorded bound. The hint conveys no rights over payloads or links.

## Placement

The caller can associate a context with a logical domain, such as a NUMA
node or a cluster sharing a cache. The domain tag is immutable between
segment creation and release. A tagged request first tries available
matching segments, then new backing from `SegmentSource::acquire_segment`.
If charged bytes would exceed the arena limit or the source declines, it
can use spare space in any domain before trying ordinary backing. The
counter rolls back failed requests. No fixed-size table limits domain IDs.

Changing the preference flushes held leases, outgoing batches and bins.
While a preference is set, private reuse bins stay closed. The context
uses leases and remote batches directly, avoiding a tag lookup on every
return in the default configuration. A lease obtained on fallback can keep serving requests until relinquished. Untagged requests
can use any segment. Direct allocations bypass this selection. The OS
source does not pin threads, discover topology or request physical binding.
The tag records the caller's preference when creating the segment.
Use separate arenas and backing sources for isolation.

## Slice ownership

The visitor holds the right to assign free territory. Transferring this right
does not transfer a leased slice. One local holds at most one lease per
class. The local mutates the bump cursor, free list and outstanding count
without atomics. It drops a full lease on refill, and gives up every lease
on flush or drop. An unleased nonempty slice retains its class. A visitor
may adopt it after observing the release of its lease bit with acquire
ordering. A matching lease, not a thread ID, identifies a local return.

A normal local publishes a remote return immediately. Both
`Arena::local_batched()` and the hosted heap can combine returns to one
word in a private mask. The batch holds at most 16 blocks and 16 KiB.
A different target word, a full batch, a refill, a flush or local
destruction publishes the mask. A parked caller must flush to make a
partial batch available to other contexts.

A slice has one incoming bit per object. The smallest stride is 16 bytes,
so 32 words cover the largest possible population of 2048 objects.
The number of words actually examined depends on the current stride.
Producer words and local state occupy separate cache lines. All 64 slots
still fit in the original 32 KiB segment header.

A remote producer divides the offset within the slice by the original
stride. A release fetch-or publishes the corresponding bit or a private
group of bits. There is no producer link in the payload and no retry
loop. This publication is the producer's last access. Only the consumer
can clear a word with an acquire exchange, subtract the population count
from the outstanding total and put the mask into local storage. It
reissues each bit at most once using the original slice base. The cursor
wraps so a busy first word cannot monopolize refill.

Unpublished returns, including those in private bins, still count as
outstanding. During retirement the directory visitor exclusively owns
the unleased slice. No consumer can clear bits or reissue an object.
Returns can only add distinct bits. An acquire scan that finds fewer
bits than the outstanding count postpones retirement. Equality proves
that all remaining producers published their last access, so the visitor
can clear the words and release the slice. A later visitor observes
those resets by acquiring the directory guard. A local that parks
without flushing still retains its leases.

## Buffered reuse

`Arena::local_buffered()` adds 49 small and 31 page-run lists. Each list
opens only on its first allocation, so a pure consumer never holds a
size-class cache of other workers' objects. An open list receives local
or foreign returns before the lease path. An object in this list still
counts as outstanding in its original slice or page map. Reissuing it
transfers the same exclusive ownership without accessing that metadata.
Once a list cannot grow, further returns take the lease or batch path.

For small classes the stride is identical across requested layouts and
guarantees the required alignment. For page runs the count must match
and requested alignment must be at most 4096. A one-page request with
larger alignment bypasses the lists even if its size is a single byte.
The private link occupies the first word of an idle allocation. Each
list starts with room for one block once opened. Seven blocks of the
largest small class (4608 B) fit in a slice. Requests just above 4 KiB
with alignment above 512 B go to the page allocator. The hot path uses
an 8 KiB table with one byte for every 16-byte size step up to 128 KiB.
The last size step in each bin gives its exact stride. A separate test
checks every size and power-of-two alignment against the full routing
logic, including the transitions to pages and unbuffered sizes.

One block in every small class costs 53.5 KiB. One run for each length
from two through sixteen pages costs 540 KiB. The remaining 1006.5 KiB
is shared by further entries and by every slot in lists for 17 to 32
pages. If there is insufficient capacity, the list can stay closed.
The charge uses stride or run capacity. The ordinary hit path changes
neither the budget nor the list limit.
The first 64 entries may span unrelated segments. Beyond 64, the
incoming block must share the segment of the current head, including
when a previously full list refills. By induction entry 64 and all
subsequent entries occupy one segment. The extension cannot pin another
segment. Classes that fit 64 blocks in one slice can grow to 512 KiB,
other lists initially stop at 64 items or 256 KiB, whichever comes first.
This caps the base cache at 1600 KiB per context.

The hosted allocator opts into `BufferedLocal::with_page_reserve()`.
After a page list has grown to at least two entries, a subsequent miss
on that empty list records its run length in a local bit mask. This
requires reuse. Merely returning a batch, even a large one, cannot earn
the extra capacity. On overflow each eligible list can charge additional
slots against a shared 2 MiB reserve when its ordinary budget or byte
limit runs out. The list still stops at 64 runs or 1536 KiB total.
For example, a 64 KiB list can grow from four runs to 24.

Once any page length qualifies, small bins that exhaust their ordinary
budget can borrow up to **256 KiB combined** from the same 2 MiB reserve.
Only the first 64 entries of each small bin qualify, subject to its
256 KiB limit. Deeper same-segment extensions still use ordinary capacity.
Page lists can consume the entire reserve first. If small bins have already
borrowed 256 KiB, page lists can charge at most 1792 KiB in total.

Two 16-bit counters record page charges in logical pages and small charges
in 16-byte units. Slots grow one at a time, without allocating backing
in advance. A hit changes neither counter. Re-enabling the option keeps
prior charges. A flush closes the lists and clears both counters and the
reuse mask. The 3648 KiB limit counts object capacity. Even a few blocks
can pin many mappings. Plain `local_buffered()` keeps its 1600 KiB limit.

The signed room count equals the smaller of capacity and 64, minus
the number of cached blocks. A positive value permits an ordinary
push. Zero or a negative value takes the overflow path, where checking
the head's segment and charging new capacity are safe. The minimum
stride bounds the negative magnitude at 32,704.

Flushing, dropping, automatic collection and the retry on allocation
failure publish private lists through the original return words or page map.
Read the link before publishing each block. After flush all lists
start closed again. Other threads cannot reclaim unpublished blocks.
Ordinary and batched locals compile without these lists.

## Page runs and direct requests

An owned `PageRun` takes the page path even for one logical page. A run
starts zeroed, spans up to 504 pages in one segment and cannot outlive its
arena. Splitting changes the two owners' bounds without changing the page
map. Dropping each owner returns only its own pages. No link is written to
their contents at return. Once published, the memory may immediately be
reassigned, discarded or unmapped. Any external references must be gone
before return.

A page return sets bits with release RMWs. Each word can be consumed as
soon as it is published. Unpublished pages still pin the segment. The
visitor clears acquired returns in the page map and recomputes affected
slice occupancy. Slab pages never use this return path. On an uncached page return,
the local remembers only the directory shard index. Its next search
starts where space was just returned. A failed search skips a second
scan if no slab was reclaimed. The slice summary can also reject
requests whose necessary intervening whole slices are unavailable.

A resize between page runs keeps the start address when the page count
shrinks. Growth tries the original segment's shard once. The live prefix
pins that segment. Under the guard, the visitor reaps published returns
and checks the whole adjacent suffix before reserving it. Private caches,
slabs and other live runs remain occupied. Growth uses the ordinary page
reservation and reuse advice, with callbacks after releasing the guard.
It adds no free space and cannot invalidate a failed-search hint. A busy
shard, locality mismatch, pending advice, occupied suffix or segment
boundary sends the request through the ordinary allocate-copy-free
path. Failure leaves the original run intact.

The segment is empty only when its header is the sole occupied slice.
An empty leased slice still occupies space. Once detached, a segment
can be returned without touching its header again. The arena also clears
pooled backing on exclusive destruction. Direct requests bypass the
directory. Release them with their exact pointer and layout before drop.

The source must provide one contiguous Rust allocation per successful
request. Kernel integrations must separately handle reentrancy, execution
context exclusion, frame lifetime, and page table or device pins. The
allocator does not infer physical ownership from a virtual address.

## Discard and reuse

On collection, sources opting into `SegmentSource::ADVISE` can reclaim
the backing of whole idle 32 KiB slices even in a live segment. The
visitor marks only slices that were touched since the previous discard.
A successful reservation in a discarded slice first requests reuse. Both
callbacks must keep the address range accessible even if the hint fails.

The visitor transfers exclusive access to the territory to a temporary
list, sets an advising flag, then drops the shard guard. Adjacent ranges
are coalesced and the source is called outside the guard. Visitors skip
the pinned segment until the last callback releases the flag. Existing
leases and remote publications may continue on other slices. No live
object shares an advised range. The full segment can still be released
regardless of which idle slices were previously discarded.

## Retention policy

An explicit local collects only on request or allocation failure unless
automatic collection is enabled. A managed local counts the capacity of
remote small returns and page returns since a refill. The first sweep
threshold is 8 MiB. It flushes its outgoing mask and visits the arena
when the heap is at least that large. Subsequent thresholds are the
larger of 8 MiB and one quarter of charged bytes. This bounds scan
frequency as live memory grows. The local hot path and other workers'
leases do not participate. There is no timer or background thread.

This policy trades some deallocation time for lower post-burst residency.
A worker that allocates continually or goes idle before reaching its
threshold can retain memory until a later explicit collection. A worker
can disable automatic collection independently. Direct allocations
are outside this sweep.

### Large mappings

The hosted heap uses `CachedSource<OsSource, 8>` for large runs.
Up to eight independent regions reuse the same 512-bit page map with 64 KiB
units. The first eight logical indices are omitted from each mapping
because the maps are external. Each region can hold 504 units. A visitor
reserves a run and stores the region index and logical start before
the payload. The caller's exact layout determines the padding and length.
Returns use the same release bitmap and pinning rules as ordinary runs.
A region in use by another visitor is skipped. When all regions are
busy, full or unavailable, the source maps the single request with
a prefix marking its independent ownership.

The hosted cache can map up to 252 MiB, including live runs. One region
can stay warm after the last large return. Each additional 16 MiB of
active run capacity, rounded up, permits one more warm region, up to eight. As the working set
shrinks, the returning context asks newly cold regions to reap their
returns. A cold region also gets a request on each of its own returns.
A request takes the visitor role from an idle region or leaves a pending
notification for its current visitor. The visitor must consume any
notification before exiting. No requester waits for the visitor.

On Linux with 4 KiB pages and `linux-thp`, the hosted heap opts into a
`RegionAdvisor`. A fresh region has 31.5 MiB of untouched space. Because
runs grow downward, each new lowest address shortens this prefix. At
the previous boundary, the visitor queries the 15 pages following the
first 4 KiB page of a 64 KiB unit. That first page holds allocator
metadata. The query uses no payload bytes, including if another context
is using or returning the run. Other regions remain available throughout.

An observation is cached until the next lower boundary. On a miss only
the boolean from the last visited region can reach a fresh mapping in
the same search. The first positive observation allows a hint on the
newly exposed part of the run, excluding the next 64 KiB sample. A
second consecutive positive observation allows a hint on the whole
remaining prefix and ends sampling on that mapping. The OS callback
skips ranges under 2 MiB. Absent evidence the first grant stays ordinary.
Reusing the same part of a region requires no syscall for this policy.
Unmapping and remapping the slot resets all observations.

Evidence can be stale. In particular, a dense phase followed by sparse
use can keep additional physical pages resident. This does not change
the 252 MiB cache limit or the rule for trimming empty mappings.
Callers constructing a `CachedSource` have no advisor by default.

The live byte count affects retention only. The occupancy map determines
whether the region is empty. A single live object can pin a cold region.
Independent mappings can exceed the cache cap. Explicit collection releases
empty regions and advises whole idle 512 KiB groups in nonempty regions.
Allocation of an ordinary 2 MiB segment bypasses these regions because
of its alignment. The global reserved-byte snapshot counts backing
requests before OS page rounding. A quota on a core arena backed by a
cached source counts requests into that source. Use an uncached source
when the backing limit must include all retained storage.

### Repeated huge requests

The hosted adapter can retain one independent mapping after a burst of
requests above 16 MiB through 64 MiB with alignment up to 4 KiB. All
such mappings have a 4 KiB prefix containing the original capacity.
Rounding the payload up to 4 KiB allows smaller and differently aligned
requests to reuse it. The maximum spare charge is 64 MiB plus 4 KiB.
The run cache, explicit arenas and over-aligned requests keep their
existing layout rules.

The first return following a drain releases the mapping and sets a
relaxed policy hint. Later returns can publish one mapping using a
release compare-exchange on an empty slot. Failed publishers unmap
their own buffers. Only an acquire exchange removing the pointer can
read the capacity, reissue the range or unmap it. A too-small spare
is released before mapping a replacement. Both collection and an
ordinary source acquisition drain the spare and reset the hint.
Concurrent returns may refill the slot during a drain. No clock or
background work runs on idle threads, so an inactive process can keep
the spare until the next such event. Explicit collection also drains
the ordinary large regions.

## Returning borrowed pointers

The core raw interface requires the original pointer returned by the
arena. Retain that pointer separately while lending a smaller typed view
to another component. A new pointer derived solely from a reference to
the payload can have narrower permissions, even at the same address.

A hosted Rust global allocator also has to accept pointers returned by
`Box`. A one-byte box can become a free-list link wider than one byte.
A 56-byte object can be followed by a 64-byte object in the same class.
Each OS acquisition exposes the full mapping's provenance before use.
On deallocation or resize the adapter also exposes the returning pointer
and recovers a pointer at that address while the block pins its original
mapping. This allows access to the old object through its returning
permission, and to the containing allocation for padding, links and
metadata. The adapter still requires exclusive ownership of the returned
allocation and the correct layout. It never probes an arbitrary address.

## Hosted thread cache

Rust thread-local storage owns each hosted lease. A failed mutable borrow
or a request while that cache is being destroyed uses a temporary lease
on the same arena. The pointer and return domain stay the same.

The x86-64 Windows GNU backend also caches a pointer to the current
thread's cell. On the tested GNU toolchain a normal Rust TLS lookup
calls `TlsGetValue` at each allocation and return. [The PE loader](https://learn.microsoft.com/en-us/windows/win32/debug/pe-format#the-tls-section)
provides a private copy of an eight-byte zero-initialized slot per thread
and module. The small assembly block in [mingw.rs](../crates/bomalloc/src/mingw.rs)
uses the Windows x64 static TLS sequence with the CRT's `_tls_index` and
a section-relative COFF relocation. It depends on the x64 PE TLS ABI,
including the TLS vector at GS offset 0x58. MSVC, GNU LLVM, other
architectures and Miri use the ordinary Rust path.

Only the owning thread touches the slot. First access borrows the stable
address of the Rust TLS value. The owner's destructor clears the slot
before dropping the lease. Callbacks still go through the cell's borrow
check. The slot does not own a second lease or store an address from
another thread. Like a native TLS implementation, this requires a
loader that initializes the module's static TLS for each thread.
The Windows job runs Rust tests and loads the C DLL from a process with
existing workers, then repeats the handoff on newly created workers.
The tests require collection to leave no outstanding mappings after
joining all workers.

## Verification boundaries

`tests/loom.rs` compiles the same `src/protocol.rs` as the allocator with
Loom atomics. It explores single and batched producers racing a drain, reissuing one
bit during a racing return, retirement across multiple words, final
release racing a handoff, concurrent lease drops in the
same word, page returns sharing a word, a prepend racing removal and
the final return notification racing a region visitor.
It uses opaque node identities and tracked cells. It does not simulate a
whole arena, the source, or the platform's memory manager.

The native and Miri integration tests exercise the real pointer paths.
For local verification with a nightly toolchain and Miri installed:

```sh
cargo test --locked --release --test loom
checks/miri.sh
```

The core tests use strict provenance. The hosted tests use both Stacked
Borrows and Tree Borrows with Miri's default exposed-provenance support.
They substitute System for the OS mapping calls and omit OS discard.
Miri warns that reconstructing a pointer can hide bugs, so those tests
provide weaker evidence than the strict core tests. The native mapping,
thread-teardown and C tests run separately.
