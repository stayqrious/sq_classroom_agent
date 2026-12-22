"""Policy used when no signed policy can be fetched or read from the cache.

It is compiled into the executable, so it cannot be edited on the device. Keep it
in step with site/policy.json, the published policy the agent normally downloads.
"""


_chrome = {
    # Block everything except the class domains. A bare host covers its subdomains.
    # URLBlocklist applies to pages and frames, so list hosts that render embedded frames too.
    "URLBlocklist": ["*"],
    "URLAllowlist": [
        # Chrome's own pages. Chrome never applies the "*" block to chrome:// pages, so these
        # open anyway; they are listed to record what class needs. Do not add "chrome://*" to
        # URLBlocklist: it also blocks Chrome's address-bar suggestions and new tab page.
        "chrome://newtab",
        "chrome://history",
        "chrome://settings",
        "chrome://sync-confirmation",
        "chrome://profile-customization",
        "chrome://welcome",
        "chrome://print",
        "data://*",  # data: pages (generated images, inline documents)
        "127.0.0.1",  # local projects
        # StayQrious and live class video
        "stayqrious.com",
        "stayq.us",
        "8x8.vc",  # Jitsi as a Service
        "daily.co",  # Daily
        "videodelivery.net",  # Cloudflare Stream
        "cloudflarestream.com",
        "cloudfront.net",
        "sq-user-uploads.s3.amazonaws.com",
        # Every *.savemydrafts21.workers.dev activity page (26 listed when this was written)
        "savemydrafts21.workers.dev",
        # Google (sign-in, Docs, Forms, Gmail) and YouTube
        "google.com",
        "google.co.in",
        "googleusercontent.com",
        "gmail.com",
        "forms.gle",
        "youtube.com",
        "youtube-nocookie.com",
        # Class tools and activities
        "canva.com",
        "canva.in",
        "canva.link",
        "figma.com",
        "chatgpt.com",
        "openai.com",
        "claude.ai",
        "garticphone.com",
        "tutorialspoint.com",
        "synthesis.com",
        "commoncoresheets.com",
        "proprofs.com",
        "gimkit.com",
        "grammarly.com",
        "code.org",
        "dwv4.netlify.app",
        "phet.colorado.edu",
        "polypad.amplify.com",
        "khanacademy.org",
        "scuffeduno.online",
        "fast.com",
        "codenames.game",
        "thejuntoinstitute.com",
        "artofproblemsolving.com",
        "skribbl.io",
        "richup.io",
        "brilliant.org",
        "wayground.com",
        "mathigon.org",
        "excalidraw.com",
        "ziteboard.com",
        "classroom.cloud",
        "www.sporcle.com/games/Cutthroat/easy-as-pie",
        "scratch.mit.edu",
        "zoho.com",
        "zoho.in",
        "zohopublic.in",
        "lilbrahmas.org",
        "codesandbox.io",
        "pickerwheel.com",
        "quizizz.com",
        "ophir.dev",
        "nutritionsource.hsph.harvard.edu",
        "wikipedia.org",
        "nasa.gov",
        "blooket.com",
        "adobe.com",
        "chromeexperiments.com",
        "onlinetonegenerator.com",
        "sciencebuddies.org",
        "calculator.net",
        "americanhistory.si.edu",
        "explainthatstuff.com",
        "decimalsquares.com",
        "gamma.app",
        "mathsisfun.com",
        "podcasts.apple.com",
        "p5js.org",
        "wheelofnames.com",
        "im.kendallhunt.com",
        "nhmath.org",
        "visnos.com",
        "engvid.com",
        "roomrecess.com",
        "ptable.com",
        "geogebra.org",
        "heyzine.com",
        "pubchem.ncbi.nlm.nih.gov",
        "psytoolkit.org",
        "moralmachine.net",
        "toytheater.com",
        "magenta-sfogliatella-b5e3fb.netlify.app",
        "mathsframe.co.uk",
        "wordwall.net",
        "teacherled.com",
        "sheppardsoftware.com",
        "topmarks.co.uk",
        "spacescale.net",
        "myfreebingocards.com/bingo-card-generator/free/c2fsne4",
        "hotandcold.app/play/",
        "splashlearn.com",
        "timestables.com",
        "akolearning.com",
        "soils4kids.org",
        "leara-elearning.com",
        "cloudflare.com",
        "mindlygames.com",
    ],
    # Open StayQrious instead of a blocked new-tab page. Chrome ignores these three on
    # Windows PCs that are not domain-joined, so there the new tab simply shows "blocked".
    "RestoreOnStartup": 4,
    "RestoreOnStartupURLs": ["https://stayqrious.com"],
    "HomepageLocation": "https://stayqrious.com",
    "NewTabPageLocation": "https://stayqrious.com",
    "IncognitoModeAvailability": 1,  # incognito disabled
    "BrowserGuestModeEnabled": False,
    # Profiles are left alone: no forced sign-in or account pattern, because Chrome can delete
    # a profile whose account stops matching. New profiles can't be added during class.
    "BrowserAddPersonEnabled": False,
    "DeveloperToolsAvailability": 2,  # developer tools disabled
    "ExtensionInstallBlocklist": ["*"],
    "DownloadRestrictions": 3,  # block all downloads
}

DEFAULT_POLICY = {
    "version": 0,
    "expires_at": None,
    "schedule": {
        "timezone": "Asia/Kolkata",
        "windows": [{"days": [1, 2, 3, 4, 5], "start": "09:30", "end": "16:30"}],
        "skip_dates": [],
        # The agent never uses the device's clock. After a reboot with no internet it can't know
        # the time until the policy server answers: "restrict" applies class rules meanwhile,
        # "allow" doesn't.
        "when_time_unknown": "restrict",
        "offline_limit_minutes": 30,
    },
    "chrome": _chrome,
    "processes": {
        # Windows: during class only the apps in "allow" run (Windows' own processes are
        # never closed, see processes.ESSENTIALS). Everything else the student opens is closed.
        "windows": {
            "mode": "allowlist",
            "allow": [
                "chrome.exe",  # Google Chrome
                "chrome_proxy.exe",  # Chrome shortcuts and installed web apps
                "chrome_pwa_launcher.exe",
                "notification_helper.exe",  # Chrome notifications
            ],
            "block": [],
        },
        # macOS and Linux run many background programs as the student, which an allowlist
        # would close too, so there only the listed apps are closed.
        "macos": {
            "mode": "blocklist",
            "allow": [],
            "block": [
                "safari", "firefox", "brave browser", "opera", "vivaldi", "microsoft edge", "chromium",
                "discord", "steam", "roblox", "robloxplayer", "minecraft", "telegram", "whatsapp",
            ],
        },
        "linux": {
            "mode": "blocklist",
            "allow": [],
            "block": [
                "firefox", "firefox-bin", "brave", "opera", "vivaldi", "microsoft-edge", "msedge",
                "chromium", "chromium-browser", "discord", "steam", "telegram-desktop", "whatsapp",
            ],
        },
    },
}
