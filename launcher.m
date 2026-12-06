#import <AppKit/AppKit.h>

static int fail(NSString *message) {
    if ([NSProcessInfo.processInfo.environment[@"NO_OPEN"] isEqualToString:@"1"]) {
        fprintf(stderr, "%s\n", message.UTF8String);
        return 1;
    }

    NSApplication *application = NSApplication.sharedApplication;
    [application setActivationPolicy:NSApplicationActivationPolicyAccessory];
    [application activateIgnoringOtherApps:YES];
    NSAlert *alert = [[NSAlert alloc] init];
    alert.alertStyle = NSAlertStyleCritical;
    alert.messageText = @"启动器错误";
    alert.informativeText = message;
    [alert runModal];
    return 1;
}

int main(void) {
    @autoreleasepool {
        NSBundle *bundle = NSBundle.mainBundle;
        NSString *script = [bundle objectForInfoDictionaryKey:@"LauncherScript"];
        NSString *action = [bundle objectForInfoDictionaryKey:@"LauncherAction"];
        if (!script.length || !action.length) return fail(@"应用缺少启动器配置，请重新安装。");

        NSTask *task = [[NSTask alloc] init];
        NSPipe *errors = [NSPipe pipe];
        task.executableURL = [NSURL fileURLWithPath:@"/bin/bash"];
        task.arguments = @[script, action];
        task.standardError = errors;

        NSError *error = nil;
        if (![task launchAndReturnError:&error]) return fail(error.localizedDescription);
        NSData *diagnostics = [errors.fileHandleForReading readDataToEndOfFile];
        [task waitUntilExit];
        if (task.terminationStatus == 0) return 0;

        NSString *message = [[NSString alloc] initWithData:diagnostics encoding:NSUTF8StringEncoding];
        message = [message stringByTrimmingCharactersInSet:NSCharacterSet.whitespaceAndNewlineCharacterSet];
        return fail(message.length ? message : @"启动器未能完成请求。");
    }
}
