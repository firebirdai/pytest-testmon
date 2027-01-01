# BitTorrent to TestTorrent

| BitTorrent | TestTorrent |
|---|---|
| Piece, named and verified by its hash | A proven answer, named by the hash of the question and the inputs it read |
| Metainfo with a Merkle tree of pieces (BEP 52) | A revision: a Merkle tree of inputs; a changed file changes only the hashes on its path |
| Swarm for one infohash | Every live run asking the same question |
| Tracker announce | Open a run and ask its questions |
| Bitfield | The first plan read: which questions are already answered |
| `interested` | A live run still has the question open |
| `have` | A peer's answer, sent at once to every interested run |
| `request` | A start: advisory, tells peers someone is trying it |
| `cancel` | Remove the test from the controller's queue when a `have` arrives |
| Endgame mode: request the last pieces from several peers, cancel on arrival | Two runs may start the same test; the first answer wins, the duplicate is harmless |
| Piece picker: prefer what nobody is fetching | Scheduler prefers tests no peer has started |
| Hash check on arrival; a bad piece is discarded | A result is bound to the inputs it read; a result for other inputs is rejected |
| Seeder leaves, pieces stay with the swarm | A run closes, its answers stay reachable |
| Choking, tit-for-tat, DHT, peer exchange | Not used. One trusted server; no incentives or peer discovery needed |


Nothing here is designed by us. Each row is the BitTorrent idea and the place it is used. See [Libraries](libraries.md) for the solution each piece pulls.
