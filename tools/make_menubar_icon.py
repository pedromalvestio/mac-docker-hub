"""Gera os ícones template da barra de menus (assets/menubar_*.png) com AppKit."""
import os
from AppKit import (NSImage, NSBitmapImageRep, NSGraphicsContext, NSColor,
                    NSBezierPath, NSImageSymbolConfiguration, NSPNGFileType,
                    NSMakeRect, NSMakeSize, NSCompositingOperationSourceOver)

ASSETS = os.path.join(os.path.dirname(os.path.abspath(__file__)), "..", "assets")


def _fallback_grid(px, filled):
    s = px / 18.0
    color = NSColor.blackColor()
    color.set()
    cell, gap, margin = 6.5 * s, 2 * s, 1.5 * s
    for r in range(2):
        for c in range(2):
            rect = NSMakeRect(margin + c * (cell + gap), margin + r * (cell + gap), cell, cell)
            path = NSBezierPath.bezierPathWithRoundedRect_xRadius_yRadius_(rect, 1.8 * s, 1.8 * s)
            if filled:
                path.fill()
            else:
                path.setLineWidth_(1.2 * s)
                path.stroke()


def render(symbol, px, filled):
    rep = NSBitmapImageRep.alloc().initWithBitmapDataPlanes_pixelsWide_pixelsHigh_bitsPerSample_samplesPerPixel_hasAlpha_isPlanar_colorSpaceName_bytesPerRow_bitsPerPixel_(
        None, px, px, 8, 4, True, False, "NSDeviceRGBColorSpace", 0, 0)
    ctx = NSGraphicsContext.graphicsContextWithBitmapImageRep_(rep)
    NSGraphicsContext.saveGraphicsState()
    NSGraphicsContext.setCurrentContext_(ctx)
    drawn = False
    try:
        img = NSImage.imageWithSystemSymbolName_accessibilityDescription_(symbol, None)
        if img is not None:
            cfg = NSImageSymbolConfiguration.configurationWithPointSize_weight_scale_(px * 0.8, 0.0, 2)
            img = img.imageWithSymbolConfiguration_(cfg)
            sz = img.size()
            k = min(px / sz.width, px / sz.height)
            w, h = sz.width * k, sz.height * k
            # tinge de preto: desenha o símbolo e pinta sobre ele
            img.drawInRect_fromRect_operation_fraction_(
                NSMakeRect((px - w) / 2, (px - h) / 2, w, h), NSMakeRect(0, 0, 0, 0),
                NSCompositingOperationSourceOver, 1.0)
            drawn = True
    except Exception as exc:
        print("SF Symbol falhou:", exc)
    if not drawn:
        _fallback_grid(px, filled)
    NSGraphicsContext.restoreGraphicsState()
    return rep


def main():
    os.makedirs(ASSETS, exist_ok=True)
    for name, symbol, filled in (("menubar_on", "rectangle.grid.2x2.fill", True),
                                 ("menubar_off", "rectangle.grid.2x2", False)):
        for px, suffix in ((18, ""), (36, "@2x")):
            rep = render(symbol, px, filled)
            data = rep.representationUsingType_properties_(NSPNGFileType, None)
            path = os.path.join(ASSETS, f"{name}{suffix}.png")
            data.writeToFile_atomically_(path, True)
            print("escrito", os.path.normpath(path))


if __name__ == "__main__":
    main()
