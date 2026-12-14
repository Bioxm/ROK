import re
from decimal import Decimal


def parse(text):
    values = text.split()
    if len(values) != 8 or values[:4] != values[4:]:
        return None
    if not all(re.fullmatch(r'\d{1,3}\.\d[KMB]', v) for v in values):
        return None
    return tuple(int(Decimal(v[:-1]) * {'K':1000,'M':1000000,'B':1000000000}[v[-1]])
                 for v in values[:4])


def balances(image):
    from PIL import Image, ImageFilter, ImageOps
    from gathering_calibration import engine
    page = Image.new('L', (320,1080), 255)
    scale = image.width / 1782
    for j, offset in enumerate((534,415,296,177)):
        x = image.width - round(offset * scale)
        radius = round(31 * scale)
        patch = image.crop((x-radius,40,x+radius,66)).convert('L').resize((248,104))
        ink = ImageOps.invert(ImageOps.autocontrast(patch))
        for row, size in ((j,3),(j+4,5)):
            page.paste(ink.filter(ImageFilter.MinFilter(size)), (36,12+row*135))
    return parse(engine().image_to_string(page,
        config='--psm 6 -c tessedit_char_whitelist=0123456789.KMB', timeout=2))


class SessionResources:
    def __init__(self):
        self.start = None
        self.delta = None

    def observe(self, image):
        if image is None:
            return
        try:
            values = balances(image)
        except Exception:
            # Optional OCR must never interrupt deployment or trigger a retry.
            return
        if values is None:
            return
        if self.start is None:
            self.start = values
        self.delta = tuple(v-b for v,b in zip(values,self.start))

    def display(self):
        delta = self.delta
        if delta is None:
            return 'Session resources (est. net)    --'
        return 'Session resources (est. net)    {:+,}     '.format(sum(delta)) + '   '.join(
            f'{name} {value:+,}' for name,value in zip(('Food','Wood','Stone','Gold'),delta))
