import argparse
import asyncio
import logging
import logging.config
from pathlib import Path


async def main():
    logging.basicConfig(level=logging.INFO)

    parser = argparse.ArgumentParser()
    parser.add_argument("version", type=str)
    parser.add_argument("server", choices=("jp", "en"))
    args = parser.parse_args()
    if any(Path("assets", region).is_dir() for region in ("jp", "en")):
        parser.error("This legacy updater cannot write to a two-region checkout.")

    from d4dj_utils.extended.manager.revision_manager import RevisionManager
    from d4dj_utils.master.asset_manager import AssetManager

    if args.server == "jp":
        asset_path = "assets"
        base_url = f"https://resources.d4dj-groovy-mix.com/{args.version}/"
    else:
        asset_path = "assets_en"
        base_url = f"https://resources.en.d4dj-world-groovy-mix.com/{args.version}/"

    revision_manager = RevisionManager(asset_path, base_url)
    await revision_manager.repair_downloads()
    await revision_manager.update_assets(lambda p: "plain" not in p)
    manager = AssetManager(asset_path)
    manager.render_charts_by_master()


if __name__ == "__main__":
    asyncio.run(main())
