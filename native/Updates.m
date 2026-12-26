#import <Cocoa/Cocoa.h>
#import <Sparkle/Sparkle.h>

// Tk drives the Cocoa run loop. All calls into Sparkle stay on that thread.
@interface EMUpdates : NSObject <SPUUpdaterDelegate>
@property BOOL busy;
@property (copy) void (^resume)(void);
@property int result;
@end

@implementation EMUpdates
- (BOOL)updater:(SPUUpdater *)updater shouldPostponeRelaunchForUpdate:(SUAppcastItem *)item
    untilInvokingBlock:(void (^)(void))installHandler {
    if (!self.busy) return NO;
    self.resume = installHandler;
    return YES;
}
- (void)updater:(SPUUpdater *)updater didFindValidUpdate:(SUAppcastItem *)item {
    self.result = 2;
}
- (void)updaterDidNotFindUpdate:(SPUUpdater *)updater error:(NSError *)error {
    self.result = 1;
}
- (void)updater:(SPUUpdater *)updater didAbortWithError:(NSError *)error {
    if (!self.result) {
        NSLog(@"Episode Matcher update check failed: %@", error);
        self.result = -1;
    }
}
@end

static EMUpdates *delegate;
static SPUStandardUpdaterController *controller;

int EMStart(void) {
    if (controller) return 1;
    delegate = [EMUpdates new];
    controller = [[SPUStandardUpdaterController alloc] initWithStartingUpdater:NO
        updaterDelegate:delegate userDriverDelegate:nil];
    NSError *error = nil;
    if (![controller.updater startUpdater:&error]) {
        NSLog(@"Updater unavailable: %@", error);
        controller = nil;
        return 0;
    }
    return 1;
}
void EMBusy(int flag) {
    delegate.busy = flag != 0;
    if (!flag && delegate.resume) {
        void (^resume)(void) = delegate.resume;
        delegate.resume = nil;
        dispatch_async(dispatch_get_main_queue(), resume);
    }
}
int EMAutomatic(void) { return controller.updater.automaticallyChecksForUpdates; }
void EMSetAutomatic(int flag) { controller.updater.automaticallyChecksForUpdates = flag != 0; }
void EMCheck(void) { [controller checkForUpdates:nil]; }
void EMProbe(void) { [controller.updater checkForUpdateInformation]; }
int EMResult(void) { return delegate.result; }
