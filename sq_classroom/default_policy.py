"""Policy used when no signed policy can be fetched or read from the cache.

It is compiled into the executable, so it cannot be edited on the device. Keep it
in step with site/policy.json, the published policy the agent normally downloads.
"""

from . import config

_chrome = {
    # Block everything except the class domains. A bare host covers its subdomains.
    # URLBlocklist applies to pages and frames, so list hosts that render embedded frames too.
    "URLBlocklist": ["*"],
    "URLAllowlist": [
        "stayqrious.com",
        "8x8.vc",  # Jitsi as a Service (live class video)
        "daily.co",  # Daily (live class video)
        "accounts.google.com",  # sign-in with the edu account
        "accounts.youtube.com",
        "www.youtube.com",  # embedded lesson videos
        "www.youtube-nocookie.com",
        "videodelivery.net",  # Cloudflare Stream
        "docs.google.com",
    ],
    # Open StayQrious instead of a blocked new-tab page. Chrome ignores these three on
    # Windows PCs that are not domain-joined, so there the new tab simply shows "blocked".
    "RestoreOnStartup": 4,
    "RestoreOnStartupURLs": ["https://stayqrious.com"],
    "HomepageLocation": "https://stayqrious.com",
    "NewTabPageLocation": "https://stayqrious.com",
    "IncognitoModeAvailability": 1,  # incognito disabled
    "BrowserGuestModeEnabled": False,
    "BrowserAddPersonEnabled": False,
    "DeveloperToolsAvailability": 2,  # developer tools disabled
    "ExtensionInstallBlocklist": ["*"],
    "DownloadRestrictions": 3,  # block all downloads
}

if config.EDU_SIGNIN_PATTERN:
    _chrome["BrowserSignin"] = 2  # force sign-in (Windows and macOS)
    _chrome["RestrictSigninToPattern"] = config.EDU_SIGNIN_PATTERN

DEFAULT_POLICY = {
    "version": 0,
    "expires_at": None,
    "schedule": {
        "timezone": "Asia/Kolkata",
        "windows": [{"days": [1, 2, 3, 4, 5], "start": "09:30", "end": "14:30"}],
        "skip_dates": [],
    },
    "chrome": _chrome,
    "processes": {
        "mode": "blocklist",
        "allow": [],
        "block": [
            # Other browsers, so Chrome's local policy cannot be sidestepped.
            "msedge.exe", "firefox.exe", "brave.exe", "opera.exe", "vivaldi.exe", "iexplore.exe",
            "safari", "firefox", "brave browser", "opera", "vivaldi", "microsoft edge",
            "firefox-bin", "brave", "microsoft-edge", "chromium", "chromium-browser",
            # Common distractions.
            "discord.exe", "discord", "steam.exe", "steam", "epicgameslauncher.exe",
            "robloxplayerbeta.exe", "roblox", "minecraft.exe", "minecraftlauncher.exe",
            "telegram.exe", "telegram", "whatsapp.exe", "whatsapp",
        ],
    },
}
