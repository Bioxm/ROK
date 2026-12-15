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
    from PIL import ImageOps
    from gathering_calibration import engine
    image = image.convert("RGB")
    w, h = image.size
    if w < 800 or h < 400:
        return None
    # Windows captures can include a title bar. Locate its neutral light band.
    def title_row(y):
        band = [image.getpixel((x, y)) for x in range(w//4, w*3//4, 20)]
        return bool(band) and sum(min(p)>195 and max(p)-min(p)<12 for p in band) > .8*len(band)
    top = 0
    if title_row(min(5, h-1)):
        for y in range(6, min(80, h//12)):
            if not title_row(y):
                top = y
                break
        if not top:
            return None
    scale = w / 1782
    ocr = engine()
    values = []
    for offset in (534, 415, 296, 177):
        x = w - round(offset*scale)
        box = (x-round(35*scale), top+round(3*scale),
               x+round(35*scale), top+round(39*scale))
        patch = image.crop(box).convert("L")
        raw = ImageOps.invert(patch)
        variants = (raw, ImageOps.autocontrast(raw),
                    ImageOps.invert(patch.point(lambda p: 255 if p>195 else 0)),
                    ImageOps.invert(patch.point(lambda p: 255 if p>160 else 0)))
        votes = {}
        for variant in variants:
            variant = variant.resize((variant.width*5, variant.height*5))
            variant = ImageOps.expand(variant, border=15, fill=255)
            text = ocr.image_to_string(variant,
                config="--psm 7 -c tessedit_char_whitelist=0123456789.KMB", timeout=4).strip()
            match = re.fullmatch(r"(\d{1,3}\.\d)[ \t]*([KMB])", text)
            if match:
                token = match[1]+match[2]
                votes[token] = votes.get(token, 0)+1
        ranked = sorted(votes.items(), key=lambda item: item[1], reverse=True)
        if not ranked or ranked[0][1]<2 or (len(ranked)>1 and ranked[0][1]==ranked[1][1]):
            return None
        values.append(ranked[0][0])
    return parse(" ".join(values+values))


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
