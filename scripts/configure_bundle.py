"""Apply release metadata before signing."""
from pathlib import Path
import plistlib
import sys

sys.path.insert(0, str(Path(__file__).resolve().parents[1]))
from updates import VERSION, BUILD

path = Path(sys.argv[1]) / "Contents" / "Info.plist"
settings = plistlib.loads(path.read_bytes())
settings.update(
    CFBundleShortVersionString=VERSION,
    CFBundleVersion=str(BUILD),
    LSMinimumSystemVersion="26.0",
    LSApplicationCategoryType="public.app-category.video",
    SUFeedURL="https://github.com/walt11/EpisodeMatcher/releases/latest/download/appcast.xml",
    SUPublicEDKey="nsSovdsMaSAvxt8VBLu3F8E1Ujt1YGK+aaaHHfgXJ10=",
    SUVerifyUpdateBeforeExtraction=True,
    SURequireSignedFeed=True,
    SURequireFeedBundleIdentifier=True,
    SUEnableAutomaticChecks=True,
    SUScheduledCheckInterval=86400,
    SUAllowsAutomaticUpdates=False,
)
path.write_bytes(plistlib.dumps(settings))
