#import <Cocoa/Cocoa.h>
#include <string.h>

static void postMediaKey(int key) {
    NSEvent *down = [NSEvent otherEventWithType:NSEventTypeSystemDefined
                                        location:NSMakePoint(0, 0)
                                   modifierFlags:0xa00
                                       timestamp:0
                                    windowNumber:0
                                         context:nil
                                         subtype:8
                                           data1:((key << 16) | (0xa << 8))
                                           data2:-1];
    CGEventRef cgDown = [down CGEvent];
    if (cgDown) {
        CGEventPost(kCGHIDEventTap, cgDown);
    }

    NSEvent *up = [NSEvent otherEventWithType:NSEventTypeSystemDefined
                                      location:NSMakePoint(0, 0)
                                 modifierFlags:0xb00
                                     timestamp:0
                                  windowNumber:0
                                       context:nil
                                       subtype:8
                                         data1:((key << 16) | (0xb << 8))
                                         data2:-1];
    CGEventRef cgUp = [up CGEvent];
    if (cgUp) {
        CGEventPost(kCGHIDEventTap, cgUp);
    }
}

int main(int argc, const char *argv[]) {
    @autoreleasepool {
        if (argc < 2) {
            return 1;
        }
        if (strcmp(argv[1], "play_pause") == 0) {
            postMediaKey(16); // NX_KEYTYPE_PLAY
        } else if (strcmp(argv[1], "next") == 0) {
            postMediaKey(17); // NX_KEYTYPE_NEXT
        } else if (strcmp(argv[1], "prev") == 0) {
            postMediaKey(18); // NX_KEYTYPE_PREVIOUS
        } else {
            return 2;
        }
    }
    return 0;
}
