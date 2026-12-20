// The installed, per-login permission owner. No display, audio or network access.
#import <AppKit/AppKit.h>
#import <CoreGraphics/CoreGraphics.h>
#import <stdio.h>
#import <unistd.h>

static BOOL ask(NSString *title, NSString *body, NSString *button) {
    NSAlert *alert = [NSAlert new];
    alert.messageText = title;
    alert.informativeText = body;
    [alert addButtonWithTitle:button];
    [[alert addButtonWithTitle:@"Cancel Setup"] setKeyEquivalent:@"\033"];
    [NSApp activateIgnoringOtherApps:YES];
    return alert.runModal == NSAlertFirstButtonReturn;
}

int main(int argc, const char **argv) {
    @autoreleasepool {
        if (geteuid() == 0) return 1;
        NSArray *args = NSProcessInfo.processInfo.arguments;
        if ([args containsObject:@"--check"]) {
            puts(CGPreflightScreenCaptureAccess() ? "granted" : "denied");
            return 0;
        }
        if (![args containsObject:@"--request"]) return 1;
        [NSApplication sharedApplication];
        [NSApp setActivationPolicy:NSApplicationActivationPolicyRegular];
        [NSApp finishLaunching];
        NSString *body = [NSString stringWithFormat:
            @"Continue only if %@ is the student's Mac account and a parent or guardian approves. "
             "For a parent account, cancel and sign in as the student.\n\n"
             "The school requires Screen Recording for a planned remote screenshot feature during class. "
             "macOS can allow access to the entire screen, including private windows. "
             "This version does not capture or send screenshots or audio. You can revoke permission "
             "in Privacy & Security at any time.", NSUserName()];
        if (!ask(@"Screen Recording is required for setup", body, @"Continue")) {
            puts("denied");
            return 0;
        }
        // The system may terminate this process to apply a privacy change.
        puts("approved");
        fflush(stdout);
        if (!CGPreflightScreenCaptureAccess()) {
            CGRequestScreenCaptureAccess();
            if (!CGPreflightScreenCaptureAccess()) {
                NSURL *settings = [NSURL URLWithString:
                    @"x-apple.systempreferences:com.apple.preference.security?Privacy_ScreenCapture"];
                [NSWorkspace.sharedWorkspace openURL:settings];
                if (!ask(@"Allow StayQrious Classroom",
                         @"In Screen Recording or Screen & System Audio Recording, enable StayQrious "
                          "Classroom. Then click Check Permission. If macOS quits this window, "
                          "the installer will check again automatically.", @"Check Permission")) {
                    puts("denied");
                    return 0;
                }
            }
        }
        return 0;
    }
}
