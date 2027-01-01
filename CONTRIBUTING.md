# Contributing to Cat

## Draw and submit a cat

1. **[Open the web editor](https://tanweixuan.github.io/Cat-pages/)** to draw and download a sitting cat. The browser editor currently supports the sitting pose. You can draw either pose in Microsoft Paint using a copy of the [sitting template](cat_templates/cat_sitting_template.png) or the [standing template](cat_templates/cat_standing_template.png).
2. Draw with a black (`#000000`) brush inside the template’s white area. Preserve the outline and every blue background pixel. Keep the original 2520 × 1680 canvas and save as PNG.
3. Give your cat a short, descriptive name using letters, digits, hyphens, and underscores. Save the file in the folder for its pose.

   | Pose | Example path |
   | --- | --- |
   | Sitting | `cats/cat_sitting_sleepy.png` |
   | Standing | `cats_2/cat_standing_sleepy.png` |

4. Open a pull request with the PNG and mention the cat’s name and pose. The PR checks validate the filename, format, dimensions, and background. Artistic feedback is advisory.

## Check a cat locally

From the repository root, install the checker’s dependencies and run it on the PNG.

```sh
python -m pip install -r scripts/requirements/cat_checker.txt
python scripts/cat_checker.py cats/cat_sitting_sleepy.png
```

The checker writes a Markdown report to `reports/`. If the image has a valid name, format and size, the annotated PNG shows changed white pixels in blue and background violations in red. The command exits with a nonzero status on failure. In a PR, download the reports from the linked Actions run.

## Try the other tools

After installing the matching requirements file, run these commands from the repository root.

| Task | Command |
| --- | --- |
| Copy a face onto the standing template | `python scripts/cat_converter.py cats/cat_sitting_sleepy.png cat_templates/cat_standing_template.png` |
| Render a drawing as text | `python scripts/cat_to_ascii.py cat_sitting_otter.png --mw 80 --mh 40` |

The converter copies only the face region. Check the result before submitting. It refuses to replace an existing drawing unless you pass `--force`.

To request ASCII art in the **ASCII Cats** discussion, post `/ascii-cat cat_sitting_otter.png --mw 80 --mh 40`. Width and height accept values from 1 to 250. Ordinary ASCII output uses only Pillow. The optional video helpers use `scripts/requirements/video.txt`.

## Develop the scripts

Use Python 3.13. Install the development dependencies, then run the tests and Ruff from the repository root.

```sh
python -m pip install -r scripts/requirements/dev.txt
python -m pytest
ruff check .
ruff format --check .
```

For individual scripts, install the matching file in [scripts/requirements/](scripts/requirements/). To regenerate the README gallery, JPEG previews, and `cats.json`, install `generate_gallery.txt` and run `python scripts/generate_gallery.py`. The gallery workflow refreshes those files on `main`.

See the [sticker publishing guide](docs/stickers.md) for the manual Telegram workflow.

## Maintain the PR checks

The preliminary workflow checks all new and modified cat PNGs against the merge base. It uses the checker from the base revision. When changing that checker, run its tests locally to verify the proposed behavior.

A separate workflow updates one PR comment with the results. With the `OAI_API_KEY` repository secret configured, passing non-draft submissions can receive an optional review via the OpenAI API. It sends the first five submitted images and their respective templates for feedback, reusing reviews for unchanged images. Set the `CAT_REVIEW_MODEL` repository variable to select a different image-capable model. The default is `gpt-5.5`. A missing key skips artistic feedback and leaves the file checks enabled.
