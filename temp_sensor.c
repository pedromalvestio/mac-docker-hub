#include <CoreFoundation/CoreFoundation.h>
#include <IOKit/IOKitLib.h>
#include <stdio.h>

typedef struct __IOHIDEventSystemClient *IOHIDEventSystemClientRef;
typedef struct __IOHIDServiceClient *IOHIDServiceClientRef;
typedef struct __IOHIDEvent *IOHIDEventRef;

extern IOHIDEventSystemClientRef IOHIDEventSystemClientCreate(CFAllocatorRef allocator);
extern int IOHIDEventSystemClientSetMatching(IOHIDEventSystemClientRef client, CFDictionaryRef match);
extern CFArrayRef IOHIDEventSystemClientCopyServices(IOHIDEventSystemClientRef client);
extern CFTypeRef IOHIDServiceClientCopyProperty(IOHIDServiceClientRef service, CFStringRef property);
extern IOHIDEventRef IOHIDServiceClientCopyEvent(IOHIDServiceClientRef service, int64_t type, int32_t options, int64_t timeout);
extern double IOHIDEventGetFloatValue(IOHIDEventRef event, int32_t field);

#define kIOHIDEventTypeTemperature 15
#define kIOHIDEventFieldTemperatureLevel (kIOHIDEventTypeTemperature << 16)

int main(void) {
    int page = 0xFF00;
    int usage = 5;
    CFNumberRef pageNum = CFNumberCreate(kCFAllocatorDefault, kCFNumberIntType, &page);
    CFNumberRef usageNum = CFNumberCreate(kCFAllocatorDefault, kCFNumberIntType, &usage);
    const void *keys[2] = { CFSTR("PrimaryUsagePage"), CFSTR("PrimaryUsage") };
    const void *vals[2] = { pageNum, usageNum };
    CFDictionaryRef match = CFDictionaryCreate(
        kCFAllocatorDefault, keys, vals, 2,
        &kCFTypeDictionaryKeyCallBacks, &kCFTypeDictionaryValueCallBacks
    );

    IOHIDEventSystemClientRef client = IOHIDEventSystemClientCreate(kCFAllocatorDefault);
    if (!client) {
        printf("{\"error\":\"no_client\",\"sensors\":[]}\n");
        CFRelease(match);
        CFRelease(pageNum);
        CFRelease(usageNum);
        return 1;
    }

    IOHIDEventSystemClientSetMatching(client, match);
    CFArrayRef services = IOHIDEventSystemClientCopyServices(client);

    double sum = 0.0;
    double max_temp = -999.0;
    int count = 0;

    printf("{\"sensors\":[");
    if (services) {
        CFIndex n = CFArrayGetCount(services);
        int printed = 0;
        for (CFIndex i = 0; i < n; i++) {
            IOHIDServiceClientRef svc = (IOHIDServiceClientRef)CFArrayGetValueAtIndex(services, i);
            IOHIDEventRef evt = IOHIDServiceClientCopyEvent(svc, kIOHIDEventTypeTemperature, 0, 0);
            if (!evt) continue;

            double val = IOHIDEventGetFloatValue(evt, kIOHIDEventFieldTemperatureLevel);
            CFRelease(evt);
            if (val <= 0.0 || val > 150.0) continue;

            char name[128] = "sensor";
            CFTypeRef prod = IOHIDServiceClientCopyProperty(svc, CFSTR("Product"));
            if (prod) {
                if (CFGetTypeID(prod) == CFStringGetTypeID()) {
                    CFStringGetCString((CFStringRef)prod, name, sizeof(name), kCFStringEncodingUTF8);
                }
                CFRelease(prod);
            }

            if (printed) printf(",");
            printf("{\"name\":\"");
            for (int c = 0; name[c]; c++) {
                if (name[c] == '"' || name[c] == '\\') putchar('_');
                else if ((unsigned char)name[c] >= 32) putchar(name[c]);
            }
            printf("\",\"c\":%.1f}", val);
            printed++;

            sum += val;
            if (val > max_temp) max_temp = val;
            count++;
        }
        CFRelease(services);
    }

    if (count > 0) {
        printf("],\"avg_c\":%.1f,\"max_c\":%.1f,\"count\":%d}\n", sum / count, max_temp, count);
    } else {
        printf("],\"avg_c\":null,\"max_c\":null,\"count\":0}\n");
    }

    CFRelease(client);
    CFRelease(match);
    CFRelease(pageNum);
    CFRelease(usageNum);
    return 0;
}
