# Sync the Telegram sticker packs

Run **Make Cat Stickers** from `main` in GitHub Actions. The default dispatch reads both packs and prints a plan after validating and rendering the local PNGs. Review the plan, then dispatch again with **Apply the plan to Telegram** selected. Leave the removals option off unless you reviewed the entries whose PNGs were deleted. The workflow uses the existing `CAT_STICKER_MAKER_BOT_TOKEN` and `TELEGRAM_USER_ID` Actions secrets. The user ID must belong to the sticker pack owner.

The workflow permits the Cat repository’s `main` branch and serializes sync runs. It checks that a publish still targets the current `main` commit. To enforce the same branch rule at the credential level, repository administrators can put the two secrets in a GitHub environment restricted to the `main` branch, reference it from this job, and remove the repository-level copies. [GitHub deployment environments](https://docs.github.com/en/actions/reference/workflows-and-actions/deployments-and-environments)

## Adopt existing packs

Telegram exposes sticker IDs without the source filenames or search keywords. Each live sticker needs a reviewed filename mapping or an explicit entry in the list of stickers to preserve before publishing can begin. [Telegram Sticker object](https://core.telegram.org/bots/api#sticker)

For the first run, choose **Export previews and a draft mapping** in **Make Cat Stickers**. This read-only mode takes precedence over the publish options. Download the `cat-sticker-inventory` artifact within seven days. It contains previews of the public stickers, their IDs and a draft mapping. You can do this entirely in Actions without copying credentials to your computer.

For a local inventory instead, install the sticker dependencies and set `CAT_STICKER_MAKER_BOT_TOKEN` in your environment. Use a checkout with the source artwork you expect the packs to contain.

```sh
python -m pip install -r scripts/requirements/cat_telegram_sticker_maker.txt
python scripts/cat_telegram_sticker_maker.py --inspect /tmp/cat-sticker-inventory
```

The command reads Telegram and writes an inventory CSV and numbered previews to the new directory. Exact pixel matches appear as filename suggestions in the CSV. Review the previews for missing or ambiguous matches, including stickers Telegram may have recompressed.

Start with `sticker-state.draft.json`, which includes only unique exact matches. Review those matches, then fill in any missing filenames and `file_unique_id` values from the CSV. Save the result as `scripts/sticker-state.json` with one entry per existing pack. Use `"sha256": null` only after verifying that the listed sticker represents the current PNG. If a remote sticker has no corresponding source file and should be retained, put its ID in `preserve`. Leave ambiguous stickers unresolved until you can identify them. Preserved stickers occupy pack slots and the sync leaves them in place.

```json
{
  "version": 1,
  "packs": {
    "Sitting_Cats_by_CatStickerMaker_bot": {
      "stickers": {
        "cat_sitting_example.png": {
          "file_unique_id": "reviewed_existing_sticker_id",
          "sha256": null
        }
      },
      "preserve": ["reviewed_manual_sticker_id"]
    }
  }
}
```

Commit the reviewed file through the normal review process, then dispatch a dry run with **Use the reviewed scripts/sticker-state.json checkpoint** selected. A subsequent publish with the same input records the current artwork hashes for the adopted entries. Repeat without that input for normal runs, which restore the newest sticker state artifact from this workflow on `main`. A bot-owned pack that does not yet exist can start with no state.

## State and recovery

The workflow saves updated state as the `cat-sticker-state` artifact, including after a partially failed publish. Download the latest checkpoint before its artifact expires and review it into `scripts/sticker-state.json` if the packs may go longer than the artifact retention period between releases. When an artifact expires or a runner loses progress before saving it, inspect the live packs and reconcile their IDs with the most recent checkpoint before publishing again. The manifest contains sticker IDs and artwork hashes. An in-progress upload also stores a bot-scoped file identifier for retrying the attachment. Credentials stay in the job environment. [GitHub artifact retention](https://docs.github.com/en/actions/how-tos/manage-workflow-runs/download-workflow-artifacts)

A publish uploads changed artwork separately, attaches it, verifies it, and preserves its predecessor’s position before removing the predecessor. If a partial replacement leaves both versions visible, rerun with the same artwork and state to finish it. Regular packs support 120 stickers, and replacing a sticker needs one free slot for the overlap. Optional removals of managed entries run after additions and replacements succeed, so they cannot make room for those operations in the same run. [Telegram sticker pack limits](https://core.telegram.org/bots/api#addstickertoset)

For local runs, use the same state checkpoint and avoid publishing while the GitHub workflow is running.

```sh
python scripts/cat_telegram_sticker_maker.py --state ./sticker-state.json
python scripts/cat_telegram_sticker_maker.py --state ./sticker-state.json --publish
```

Set `TELEGRAM_USER_ID` in the local environment before publishing. Add `--allow-removals` to either command to include managed stickers whose PNGs were deleted in the dry run or publish. A local publish locks the selected state path. If a terminated process left a lock file in place, first verify that the publisher has stopped, then remove that lock to resume.
