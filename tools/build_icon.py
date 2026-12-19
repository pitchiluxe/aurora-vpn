"""Render the owned vector artwork to PNG and a seven-resolution Windows ICO."""
import os
os.environ.setdefault('QT_QPA_PLATFORM','offscreen')
import struct
from pathlib import Path
from PyQt6.QtCore import QBuffer, QIODevice, QRectF
from PyQt6.QtGui import QImage, QPainter
from PyQt6.QtSvg import QSvgRenderer
from PyQt6.QtWidgets import QApplication

def build():
    app=QApplication.instance() or QApplication([])
    root=Path(__file__).resolve().parents[1]/'aurora'/'assets'
    renderer=QSvgRenderer(str(root/'aurora.svg'))
    if not renderer.isValid(): raise ValueError('Icon SVG is invalid')
    images=[]
    for size in (16,24,32,48,64,128,256,512):
        image=QImage(size,size,QImage.Format.Format_ARGB32); image.fill(0)
        painter=QPainter(image); painter.setRenderHint(QPainter.RenderHint.Antialiasing)
        renderer.render(painter,QRectF(0,0,size,size)); painter.end()
        if size==512:
            assert image.save(str(root/'aurora.png')); continue
        buffer=QBuffer(); buffer.open(QIODevice.OpenModeFlag.WriteOnly)
        assert image.save(buffer,'PNG'); images.append((size,bytes(buffer.data())))
    offset=6+16*len(images); entries=[]
    for size,png in images:
        entries.append(struct.pack('<BBBBHHII',size%256,size%256,0,0,1,32,len(png),offset)); offset+=len(png)
    (root/'aurora.ico').write_bytes(struct.pack('<HHH',0,1,len(images))+b''.join(entries)+b''.join(png for _,png in images))
    print('Built aurora.ico (16–256 px) and aurora.png (512 px)')

if __name__=='__main__': build()
