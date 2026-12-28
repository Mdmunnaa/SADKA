"""
Blog HTML is written by staff in CKEditor and shown with |safe, so it is
cleaned on every save: only normal formatting tags survive — no <script>,
no onclick=..., no javascript: links. This protects visitors even if a
staff account is ever compromised, and also covers machine-translated text.
"""
import nh3

ALLOWED_TAGS = {
    'p', 'br', 'hr', 'h1', 'h2', 'h3', 'h4', 'h5', 'h6',
    'strong', 'b', 'em', 'i', 'u', 's', 'del', 'sub', 'sup', 'mark', 'small', 'span', 'div',
    'a', 'ul', 'ol', 'li', 'blockquote', 'pre', 'code',
    'figure', 'figcaption', 'img', 'oembed',
    'table', 'thead', 'tbody', 'tfoot', 'tr', 'th', 'td', 'caption', 'colgroup', 'col',
    'input', 'label',  # CKEditor to-do lists
}
_COMMON = {'class', 'style'}
ALLOWED_ATTRIBUTES = {
    '*': _COMMON,
    'a': _COMMON | {'href', 'title', 'target'},
    'img': _COMMON | {'src', 'alt', 'width', 'height', 'srcset', 'sizes', 'loading'},
    'oembed': {'url'},
    'td': _COMMON | {'colspan', 'rowspan'},
    'th': _COMMON | {'colspan', 'rowspan', 'scope'},
    'col': _COMMON | {'span'},
    'input': {'type', 'checked', 'disabled'},
}
ALLOWED_STYLE_PROPERTIES = {
    'width', 'height', 'max-width', 'text-align', 'float', 'margin', 'margin-left', 'margin-right',
    'border', 'border-color', 'border-style', 'border-width', 'background-color', 'color',
    'padding', 'vertical-align', 'aspect-ratio',
}


def clean_html(html):
    if not html:
        return html
    return nh3.clean(
        html,
        tags=ALLOWED_TAGS,
        attributes=ALLOWED_ATTRIBUTES,
        url_schemes={'http', 'https', 'mailto', 'tel'},
        filter_style_properties=ALLOWED_STYLE_PROPERTIES,
        link_rel='noopener noreferrer',
    )
