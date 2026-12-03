"""Gera assets/AppIcon.icns (squircle azul->indigo com grade 2x2 branca)."""
import os
import shutil
import subprocess
from AppKit import (NSImage, NSBitmapImageRep, NSGraphicsContext, NSColor,
                    NSBezierPath, NSGradient, NSImageSymbolConfiguration,
                    NSPNGFileType, NSMakeRect, NSCompositingOperationSourceOver,
                    NSCompositingOperationSourceIn)

ASSETS = os.path.normpath(os.path.join(os.path.dirname(os.path.abspath(__file__)), "..", "assets"))


def white_glyph(size):
    img = NSImage.imageWithSystemSymbolName_accessibilityDescription_("rectangle.grid.2x2.fill", None)
    if img is None:
        return None
    cfg = NSImageSymbolConfiguration.configurationWithPointSize_weight_scale_(size, 0.0, 2)
    img = img.imageWithSymbolConfiguration_(cfg)
    sz = img.size()
    out = NSImage.alloc().initWithSize_(sz)
    out.lockFocus()
    img.drawAtPoint_fromRect_operation_fraction_((0, 0), NSMakeRect(0, 0, 0, 0), NSCompositingOperationSourceOver, 1.0)
    NSColor.whiteColor().set()
    from AppKit import NSRectFillUsingOperation
    NSRectFillUsingOperation(NSMakeRect(0, 0, sz.width, sz.height), NSCompositingOperationSourceIn)
    out.unlockFocus()
    return out


def render(px=1024):
    rep = NSBitmapImageRep.alloc().initWithBitmapDataPlanes_pixelsWide_pixelsHigh_bitsPerSample_samplesPerPixel_hasAlpha_isPlanar_colorSpaceName_bytesPerRow_bitsPerPixel_(
        None, px, px, 8, 4, True, False, "NSDeviceRGBColorSpace", 0, 0)
    NSGraphicsContext.saveGraphicsState()
    NSGraphicsContext.setCurrentContext_(NSGraphicsContext.graphicsContextWithBitmapImageRep_(rep))
    # margem padrão do macOS: corpo ~824px dentro de 1024
    body = px * 0.8047
    off = (px - body) / 2
    rect = NSMakeRect(off, off, body, body)
    path = NSBezierPath.bezierPathWithRoundedRect_xRadius_yRadius_(rect, body * 0.225, body * 0.225)
    grad = NSGradient.alloc().initWithStartingColor_endingColor_(
        NSColor.colorWithSRGBRed_green_blue_alpha_(0.10, 0.36, 0.85, 1),
        NSColor.colorWithSRGBRed_green_blue_alpha_(0.30, 0.16, 0.62, 1))
    grad.drawInBezierPath_angle_(path, -60)
    glyph = white_glyph(body * 0.5)
    if glyph is not None:
        sz = glyph.size()
        k = body * 0.5 / max(sz.width, sz.height)
        w, h = sz.width * k, sz.height * k
        glyph.drawInRect_fromRect_operation_fraction_(
            NSMakeRect((px - w) / 2, (px - h) / 2, w, h), NSMakeRect(0, 0, 0, 0),
            NSCompositingOperationSourceOver, 1.0)
    else:
        NSColor.whiteColor().set()
        cell, gap = body * 0.19, body * 0.06
        start = (px - (2 * cell + gap)) / 2
        for r in range(2):
            for c in range(2):
                rr = NSMakeRect(start + c * (cell + gap), start + r * (cell + gap), cell, cell)
                NSBezierPath.bezierPathWithRoundedRect_xRadius_yRadius_(rr, cell * 0.25, cell * 0.25).fill()
    NSGraphicsContext.restoreGraphicsState()
    return rep


def resized(rep, px):
    out = NSBitmapImageRep.alloc().initWithBitmapDataPlanes_pixelsWide_pixelsHigh_bitsPerSample_samplesPerPixel_hasAlpha_isPlanar_colorSpaceName_bytesPerRow_bitsPerPixel_(
        None, px, px, 8, 4, True, False, "NSDeviceRGBColorSpace", 0, 0)
    NSGraphicsContext.saveGraphicsState()
    NSGraphicsContext.setCurrentContext_(NSGraphicsContext.graphicsContextWithBitmapImageRep_(out))
    from AppKit import NSImageInterpolationHigh
    NSGraphicsContext.currentContext().setImageInterpolation_(NSImageInterpolationHigh)
    img = NSImage.alloc().initWithSize_((rep.pixelsWide(), rep.pixelsHigh()))
    img.addRepresentation_(rep)
    img.drawInRect_fromRect_operation_fraction_(NSMakeRect(0, 0, px, px), NSMakeRect(0, 0, 0, 0),
                                                NSCompositingOperationSourceOver, 1.0)
    NSGraphicsContext.restoreGraphicsState()
    return out


def main():
    iconset = os.path.join(ASSETS, "AppIcon.iconset")
    shutil.rmtree(iconset, ignore_errors=True)
    os.makedirs(iconset)
    master = render(1024)
    for base in (16, 32, 128, 256, 512):
        for scale in (1, 2):
            px = base * scale
            rep = master if px == 1024 else resized(master, px)
            name = f"icon_{base}x{base}{'@2x' if scale == 2 else ''}.png"
            rep.representationUsingType_properties_(NSPNGFileType, None).writeToFile_atomically_(
                os.path.join(iconset, name), True)
    subprocess.run(["iconutil", "-c", "icns", iconset, "-o", os.path.join(ASSETS, "AppIcon.icns")], check=True)
    shutil.rmtree(iconset, ignore_errors=True)
    print("escrito", os.path.join(ASSETS, "AppIcon.icns"))


if __name__ == "__main__":
    main()
