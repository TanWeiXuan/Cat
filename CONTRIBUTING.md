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
