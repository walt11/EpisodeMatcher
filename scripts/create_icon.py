"""Create an original, high-DPI icon from primitive artwork."""
from pathlib import Path
from PIL import Image, ImageDraw
import sys
root=Path(sys.argv[1])
size=1024
im=Image.new("RGBA",(size,size))
d=ImageDraw.Draw(im)
d.rounded_rectangle((70,70,954,954),radius=205,fill="#172D46")
d.rounded_rectangle((157,223,868,779),radius=91,fill="#254461")
for n, y in enumerate((282,439,596)):
    d.rounded_rectangle((222,y,790,y+115),radius=30,fill="#EDF4F9" if n==1 else "#89A6BC")
    d.polygon([(271,y+28),(271,y+85),(326,y+56)],fill="#172D46")
    d.rounded_rectangle((362,y+42,561,y+62),radius=10,fill="#57778F")
d.ellipse((625,591,900,866),fill="#27B88A",outline="#172D46",width=15)
d.line([(690,729),(749,787),(847,675)],fill="white",width=30,joint="curve")
root.mkdir(parents=True,exist_ok=True)
for points in (16,32,128,256,512):
    for scale in (1,2):
        im.resize((points*scale,points*scale),Image.Resampling.LANCZOS).save(root/f"icon_{points}x{points}{'@2x' if scale==2 else ''}.png")
