# Paperbridge frozen-suite runtime replay

The replay sent the same 20 frozen questions to the saved direct-run agent through runtime `797da44cbd139c9c76c1858484b1da0972477618` and the same Granite model on Cloudflare Workers AI. The automated score moved from **16/20 to 20/20**, with all four refusals passing and zero unscored cases. The original definition, suite and both source snapshots match the recorded pre-run hashes, the post-run files and their committed copies. Audit verified all 20 embedded traces, 26 returned citations and the exact source excerpts from the frozen keys. [Replay summary](summary.json) · [Scorecard with traces](scorecard.json) · [Original run](../AUDIT.md)

| Previous failure | Replay response |
| --- | --- |
| Availability of kits for Youth and Visitor cardholders | Correctly says kits are unavailable for either card type. |
| Unspecified overdue item | Asks whether the item is a book or an activity kit. |
| Initial loan period with no card type | Asks which of the three card types applies. |
| Book limit with no card type | Asks which of the three card types applies. |

The two-part reply that initially passed with the incorrect kit policy now correctly states that Youth and Visitor cards cannot borrow kits. Its Visitor card answer cites the separate membership guide. Both clarification replies that ask about card type include the supported Visitor option alongside the two examples in the frozen keys. [Frozen cases](../evals.json) · [Borrowing guide](../sources/borrowing.md) · [Membership guide](../sources/membership.md)

The passing 14-day renewal reply (`single-3d6d06c93e53f10e`) follows its frozen key but omits the guide's adjacent instruction to renew before the due date. Read on its own, the answer can suggest that having no hold is sufficient. The separate held-or-overdue answer states the full restriction. Some otherwise grounded replies include unnecessary policy details or citations. The replay measures the saved agent on these previously generated questions, and the usage totals in the original summary cover the process's shared budget, including a separate probe. [Scorecard](scorecard.json) · [Borrowing guide](../sources/borrowing.md)
