# The domain mapping: BitTorrent → TestTorrent

The client is BitTorrent with parts removed and nothing added. We own the whole domain: every test, the server, every prover.
Sources: BEP 3 (protocol), BEP 52 (Merkle trees), BEP 9 (metadata from peers), Cohen 2003 (piece selection, endgame). See `research/RESEARCH.md`.

## Things
| BitTorrent | TestTorrent | Domain word |
|---|---|---|
| Torrent, named by its infohash | One project state, named by the id of its tree | root |
| Merkle tree of file pieces (BEP 52) | Tree of files and listings; a changed file changes one path | fact |
| Metadata fetched from the swarm (BEP 9) | Discovery: a question whose answer is a file's list of questions | question, answer |
| Piece | The open questions of one test file | (piece) |
| Block | One question: discover, set up, call, clean up | question |
| Piece layers below a file (BEP 52) | A split: a file named as its parts (each function; the module without bodies), so a body edit changes one part | fact |
| Handshake: what this peer is and supports | A bind: what this machine has for a name outside the root (environment name, package version) | answer |
| Piece data | An outcome plus what was consumed | answer |
| Tracker + permanent seed | The one trusted server | server |
| Peer | One prover process with its own run | peer |
| Swarm | Every live peer whose root shares questions, on one machine or across PRs | swarm |

## Messages
| BitTorrent | TestTorrent | Server request |
|---|---|---|
| Have-all / bitfield of the seed before download | Ensure the root: ask by id, send only missing facts, children first | `POST …/exchanges` |
| Announce to the tracker | Open a run for a root | `PUT /v2/runs/{run}` |
| Bitfield | Read what is left, once | `GET …/plan?state=remaining` |
| `have` | An answer arrived | `GET …/events` |
| `interested` | This run still has the question open | implied by the open run |
| `request` | Start: tell peers someone is on it; learn if already answered | `PUT …/attempts/{batch}` |
| `piece` | Report the answer, after ensuring what it consumed | `exchanges`, `PUT …/observations/{batch}` |
| `cancel` | Drop a queued question when its `have` arrives | none |
| Leave; pieces stay seeded | Complete the run; answers stay | `PUT …/completion` |

## Rules
| BitTorrent rule | Here |
|---|---|
| Random first piece | Pick a random file nobody has started |
| Strict priority: finish a piece before starting another | Finish a file's questions before taking another file |
| Rarest first | A question nobody has started is the rarest; same pick |
| Endgame: when every piece is requested, request the rest from all; first arrival wins, cancel the others | When every open question has been started, start one anyway; the first answer stands |
| A seed never downloads | A found answer is never asked |
| The first seed is the only source until others have the piece | The first prover runs the test; every later peer only needs the `have` |

## Removed, because the domain is ours
| BitTorrent part | Why not here |
|---|---|
| Hash check on arrival | By contract an answer is shared only with a complete fingerprint, and only our provers report. A proved fingerprint is trusted: that is the work saved |
| Choking, tit-for-tat, incentives | No strangers; nobody withholds |
| DHT, peer exchange, peer-to-peer connections | Peers meet only at the server |
| Upload slots, rate limits | The server is the only counterpart |

## Added: nothing
Whether an answer holds under a root is the server's graph (Fluree), not the client's concern. The client never decides it.

## What the client is made of
| Part | From |
|---|---|
| Wire calls | Generated from the server's API document |
| Feed | httpx-sse |
| What a test consumed: files | strace over the process tree, read by a small Zig program |
| What a test consumed: functions | Python `sys.monitoring`, `ast` |
| A child per call | `os.fork` and pytest's hooks |
| Ensure the root | A small Zig program built from the server's own code for ids |
| The loop | Thin Python: bitfield, have, pick, request, report, endgame |
