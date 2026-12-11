import json
import math
import re
import shutil
import tempfile
import time
import unicodedata
import zipfile
from pathlib import Path
from email.utils import parsedate_to_datetime
from html.parser import HTMLParser
from urllib.error import HTTPError, URLError
from urllib.parse import parse_qs, unquote, urlencode, urljoin, urlsplit
from urllib.request import HTTPRedirectHandler, Request, build_opener

import atelier as core

WALLHAVEN_API = 'https://wallhaven.cc/api/v1'
VSTHEMES_CATALOG = 'https://vsthemes.org/en/wallpapers/'
WALLHAVEN_SITES = {'wallhaven.cc', 'www.wallhaven.cc', 'whvn.cc', 'w.wallhaven.cc'}
VS_SUFFIXES = {'.mp4', '.webm', '.mkv', '.mov', '.m4v', '.zip'}
IMAGE_LIMIT = 40 * 1024**2
PROJECT_LIMIT = 1024**3
RETRY_AT = {}


def checked_url(value, allowed):
    try:
        parts = urlsplit(value.strip())
        valid = (parts.scheme == 'https' and parts.hostname and allowed(parts.hostname)
                 and parts.username is None and parts.password is None and parts.port in (None, 443))
    except ValueError:
        valid = False
    if not valid or any(ord(char) < 32 or ord(char) == 127 for char in value):
        raise ValueError('Colle une adresse HTTPS du site choisi.')
    return parts._replace(fragment='')


def is_vsthemes(host):
    return host == 'vsthemes.org' or host.endswith('.vsthemes.org')


class SiteRedirect(HTTPRedirectHandler):
    def __init__(self, allowed):
        self.allowed = allowed

    def redirect_request(self, req, fp, code, msg, headers, newurl):
        try:
            checked_url(newurl, self.allowed)
        except ValueError as error:
            raise RuntimeError('Le site redirige vers un autre service. Ouvre la fiche dans ton navigateur.') from error
        return super().redirect_request(req, fp, code, msg, headers, newurl)


class RateLimited(RuntimeError):
    def __init__(self, seconds):
        self.seconds = max(1, math.ceil(seconds))
        if self.seconds >= 60:
            delay = f'{math.ceil(self.seconds / 60)} min'
        else:
            delay = f'{self.seconds} s'
        super().__init__(f'Le serveur limite les requêtes. Réessaie dans environ {delay}.')


def retry_delay(header):
    if header:
        try:
            return max(1, int(header))
        except ValueError:
            try:
                return max(1, parsedate_to_datetime(header).timestamp() - time.time())
            except (TypeError, ValueError, OverflowError):
                pass
    return 60


def request(url, allowed):
    address = checked_url(url, allowed)
    url = address.geturl()
    host = 'vsthemes.org' if is_vsthemes(address.hostname) else address.hostname
    remaining = RETRY_AT.get(host, 0) - time.monotonic()
    if remaining > 0:
        raise RateLimited(remaining)
    opener = build_opener(SiteRedirect(allowed))
    try:
        return opener.open(Request(url, headers={'User-Agent': 'Atelier-du-bureau/1.0'}), timeout=12)
    except HTTPError as error:
        if error.code == 429:
            seconds = retry_delay(error.headers.get('Retry-After') if error.headers else None)
            RETRY_AT[host] = time.monotonic() + seconds
            raise RateLimited(seconds) from error
        if error.code in (401, 403):
            raise RuntimeError('Le site demande un accès par le navigateur.') from error
        if error.code == 404:
            raise RuntimeError('Le fond demandé est introuvable.') from error
        raise RuntimeError(f'Le site a renvoyé une erreur HTTP {error.code}.') from error
    except (TimeoutError, URLError, OSError) as error:
        raise RuntimeError('Le site est injoignable depuis l’Atelier.') from error


def bounded_read(response, maximum):
    data = response.read(maximum + 1)
    if len(data) > maximum:
        raise RuntimeError('La réponse du site est trop volumineuse.')
    return data


def wallhaven_data(path):
    with request(WALLHAVEN_API + path, {'wallhaven.cc'}.__contains__) as response:
        try:
            return json.loads(bounded_read(response, 2 * 1024**2))
        except (UnicodeError, ValueError) as error:
            raise RuntimeError('Wallhaven a renvoyé une réponse illisible.') from error


def wallpaper_info(record):
    identifier = record.get('id', '')
    if record.get('purity') != 'sfw' or not re.fullmatch(r'[a-z0-9]{6}', identifier):
        return None
    image = checked_url(record.get('path', ''), {'w.wallhaven.cc'}.__contains__)
    thumbnail = checked_url(record.get('thumbs', {}).get('small', ''), {'th.wallhaven.cc'}.__contains__)
    if not re.fullmatch(rf'/full/{identifier[:2]}/wallhaven-{identifier}\.(?:jpg|jpeg|png|webp)', image.path):
        raise ValueError('Le lien du fichier Wallhaven est invalide.')
    return {
        'id': identifier, 'image': image.geturl(), 'thumbnail': thumbnail.geturl(),
        'resolution': record.get('resolution') or '',
        'url': f'https://wallhaven.cc/w/{identifier}',
    }


def search_wallhaven(query, page):
    parameters = urlencode({
        'q': query.strip(), 'purity': '100', 'sorting': 'toplist' if not query.strip() else 'relevance',
        'page': page,
    })
    result = wallhaven_data('/search?' + parameters)
    cards = []
    for record in result.get('data', []):
        try:
            card = wallpaper_info(record)
        except (TypeError, ValueError):
            continue
        if card:
            cards.append(card)
    return cards, int(result.get('meta', {}).get('last_page') or 1)


def lookup_wallhaven(url):
    address = checked_url(url, WALLHAVEN_SITES.__contains__)
    match = re.fullmatch(r'(?:/w)?/([a-z0-9]{6})/?', address.path)
    if not match and address.hostname == 'w.wallhaven.cc':
        match = re.fullmatch(r'/full/[a-z0-9]{2}/wallhaven-([a-z0-9]{6})\.(?:jpg|jpeg|png|webp)', address.path)
    if match is None:
        raise ValueError('Colle le lien d’une fiche Wallhaven, par exemple wallhaven.cc/w/xxxxxx.')
    card = wallpaper_info(wallhaven_data('/w/' + match[1]).get('data', {}))
    if card is None:
        raise ValueError('Seuls les fonds grand public de Wallhaven sont disponibles dans l’Atelier.')
    return card


def wallhaven_thumbnail(card):
    with request(card['thumbnail'], {'th.wallhaven.cc'}.__contains__) as response:
        if not response.headers.get_content_type().startswith('image/'):
            raise ValueError('Aperçu indisponible.')
        return bounded_read(response, 1024**2)


def download(url, allowed, suffixes, limit, source_url=None):
    core.DATA.mkdir(parents=True, exist_ok=True)
    with tempfile.TemporaryDirectory(dir=core.DATA, prefix='.telechargement-') as scratch:
        with request(url, allowed) as response:
            header_name = response.headers.get_filename()
            url_name = Path(unquote(urlsplit(response.geturl()).path)).name
            name = Path((header_name or url_name).replace('\\', '/')).name
            suffix = Path(name).suffix.lower()
            if suffix not in suffixes and Path(url_name).suffix.lower() in suffixes:
                name, suffix = url_name, Path(url_name).suffix.lower()
            media_type = response.headers.get_content_type()
            if suffix not in suffixes or media_type in ('text/html', 'application/xhtml+xml'):
                raise ValueError('Ce lien ne fournit pas de fichier compatible. Ouvre la fiche pour le télécharger.')
            if suffix in core.IMAGE_SUFFIXES and not (media_type.startswith('image/') or media_type == 'application/octet-stream'):
                raise ValueError('Le serveur n’a pas donné de véritable fichier image.')
            size = response.headers.get('Content-Length', '')
            free = shutil.disk_usage(scratch).free
            if size.isdigit() and (int(size) > limit or 2 * int(size) > free):
                raise ValueError('Le fichier dépasse la limite de taille ou l’espace disque disponible.')
            destination = Path(scratch) / name
            count = 0
            with destination.open('wb') as out:
                while chunk := response.read(256 * 1024):
                    count += len(chunk)
                    if count > limit or 2 * count > free:
                        raise ValueError('Le téléchargement dépasse la limite de taille ou l’espace disque disponible.')
                    out.write(chunk)
        check_project_size(destination)
        return core.import_wallpaper(destination, source_url=source_url)


def check_project_size(path):
    if path.suffix.lower() != '.zip':
        return
    try:
        with zipfile.ZipFile(path) as archive:
            members = archive.infolist()
            expanded = sum(member.file_size for member in members)
            if len(members) > 30_000 or expanded > 2 * PROJECT_LIMIT or expanded > shutil.disk_usage(path.parent).free:
                raise ValueError('L’archive est trop volumineuse une fois extraite.')
    except zipfile.BadZipFile as error:
        raise ValueError('Le fichier téléchargé n’est pas une archive ZIP lisible.') from error


def import_wallhaven(card):
    for entry in core.load().get('library', []):
        if entry.get('source_url') == card['url'] and core.asset_path(entry).is_file():
            return entry
    return download(card['image'], {'w.wallhaven.cc'}.__contains__, {'.jpg', '.jpeg', '.png', '.webp'},
                    IMAGE_LIMIT, card['url'])


def vsthemes_link(url):
    address = url.strip() or VSTHEMES_CATALOG
    if '://' not in address:
        address = 'https://' + address
    return checked_url(address, is_vsthemes).geturl()


def vsthemes_source_url(url):
    address = checked_url(url, is_vsthemes)
    if vsthemes_file_link(url):
        # Keep the public attachment number and drop credentials or signed parameters.
        query = parse_qs(address.query)
        public = {key: values[0] for key, values in query.items()
                  if key in ('do', 'id') and len(values) == 1
                  and re.fullmatch(r'(?:download|[0-9]+)', values[0])}
        address = address._replace(query=urlencode(public))
    else:
        address = address._replace(query='')
    return address.geturl()


def existing_vsthemes_import(url):
    identity = vsthemes_source_url(url)
    return next((entry for entry in core.load().get('library', [])
                 if entry.get('source_url') == identity and core.asset_path(entry).exists()), None)


def import_vsthemes(url, *, page_url=None):
    address = checked_url(url, is_vsthemes)
    if not vsthemes_file_link(address.geturl()):
        raise ValueError('Le lien proposé ne correspond pas à un téléchargement VSThemes.')
    identity = vsthemes_source_url(page_url or url)
    return download(address.geturl(), is_vsthemes, VS_SUFFIXES, PROJECT_LIMIT, identity)


def saved_vs_projects(downloads):
    if not downloads or not Path(downloads).is_dir():
        return []
    rows = {}
    for file in Path(downloads).iterdir():
        if 'vsthemes' not in file.name.casefold() or file.is_symlink():
            continue
        try:
            modified = file.stat().st_mtime
            if file.is_dir():
                manifests = [file / 'project.json', *file.glob('*/project.json')]
                path = next((manifest.parent for manifest in manifests if manifest.is_file()), None)
                if path is None:
                    continue
                metadata, _ = core.scene_project(path)
                title = str(metadata.get('title') or path.name)
                project = True
            elif file.is_file() and file.suffix.lower() in VS_SUFFIXES:
                path, title, project = file, file.stem, False
            else:
                continue
        except (OSError, ValueError, TypeError):
            continue
        identifier = re.match(r'^\d+', file.name)
        key = identifier[0] if identifier else file.stem.casefold()
        current = rows.get(key)
        if current is None or (project, modified) > (current[0], current[1]):
            rows[key] = (project, modified, title, path)
    return sorted(rows.values(), key=lambda row: row[1], reverse=True)


def matching_vs_project(url, downloads):
    stem = Path(unquote(urlsplit(url).path)).stem
    slug = re.sub(r'^\d+-', '', stem)
    def words(title):
        normalized = unicodedata.normalize('NFKD', title.casefold())
        return set(re.findall(r'[a-z0-9]+', ''.join(ch for ch in normalized if not unicodedata.combining(ch))))
    wanted = words(slug)
    if len(wanted) < 2:
        return None
    local = [path for is_project, _, title, path in saved_vs_projects(downloads)
             if is_project and wanted <= words(title)]
    return local[0] if len(local) == 1 else None


def vsthemes_download_choices(url):
    if vsthemes_file_link(url):
        return [(url, Path(unquote(urlsplit(url).path)).name or 'Télécharger')]
    path = urlsplit(url).path
    if not (('/wallpapers/' in path and path.endswith('.html')) or re.fullmatch(r'/s/\d+/?', path)):
        raise ValueError('Colle le lien de la fiche du fond, ou son lien de téléchargement.')
    base, _, _, links, _ = read_vsthemes_page(url, include_preview=False)
    if '/wallpapers/' not in urlsplit(base).path:
        raise ValueError('Ce lien ne mène pas à une fiche de fond VSThemes.')
    choices = [(target, caption) for target, caption in links if vsthemes_file_link(target)]
    if not choices:
        raise ValueError('La fiche demande de lancer le téléchargement dans le navigateur. Importe ensuite le ZIP ou la vidéo.')
    return choices


def vsthemes_file_link(url):
    address = urlsplit(url)
    path = Path(unquote(address.path))
    download_routes = {'download', 'downloads', 'files', 'attachments'}
    return (path.suffix.lower() in VS_SUFFIXES or
            any(part.casefold() in download_routes for part in path.parts[1:]) or
            parse_qs(address.query).get('do') == ['download'])


class VSThemesPage(HTMLParser):
    def __init__(self, base):
        super().__init__()
        self.base = base
        self.title = ''
        self.in_title = False
        self.metadata = {}
        self.links = {}

    def handle_starttag(self, tag, attrs):
        details = dict(attrs)
        if tag == 'title':
            self.in_title = True
        elif tag == 'meta':
            field = details.get('property') or details.get('name')
            if field in ('og:title', 'og:image', 'og:description', 'description'):
                self.metadata[field] = details.get('content') or ''
        elif tag == 'a' and details.get('href') and len(self.links) < 30:
            try:
                address = checked_url(urljoin(self.base, details['href']), is_vsthemes)
            except ValueError:
                return
            url = address.geturl()
            if url == self.base:
                return
            if vsthemes_file_link(url):
                caption = details.get('title') or 'Télécharger ce fond'
            elif '/wallpapers/' in address.path:
                slug = unquote(Path(address.path).stem)
                caption = details.get('title') or re.sub(r'^\d+-', '', slug).replace('-', ' ').capitalize()
                caption = caption or 'Fonds VSThemes'
            else:
                return
            self.links.setdefault(url, ' '.join(caption.split())[:100])

    def handle_endtag(self, tag):
        if tag == 'title':
            self.in_title = False

    def handle_data(self, data):
        if self.in_title:
            self.title += data


def read_vsthemes_page(url, *, include_preview=True):
    with request(url, is_vsthemes) as response:
        if response.headers.get_content_type() not in ('text/html', 'application/xhtml+xml'):
            raise ValueError('Ce lien ne contient pas une fiche VSThemes.')
        base = response.geturl()
        parser = VSThemesPage(base)
        encoding = response.headers.get_content_charset() or 'utf-8'
        content = bounded_read(response, 4 * 1024**2)
        try:
            parser.feed(content.decode(encoding, 'replace'))
        except LookupError:
            parser.feed(content.decode('utf-8', 'replace'))
    title = ' '.join((parser.metadata.get('og:title') or parser.title or 'VSThemes').split())[:180]
    description = ' '.join((parser.metadata.get('og:description') or parser.metadata.get('description') or '').split())[:650]
    preview = None
    if include_preview and (image := parser.metadata.get('og:image')):
        try:
            with request(urljoin(base, image), is_vsthemes) as response:
                if response.headers.get_content_type().startswith('image/'):
                    preview = bounded_read(response, 2 * 1024**2)
        except (OSError, RuntimeError, ValueError):
            pass
    return base, title, description, tuple(parser.links.items()), preview
