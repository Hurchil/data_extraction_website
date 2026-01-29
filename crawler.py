import asyncio
import re
import os
from urllib.parse import urljoin, urlparse
from playwright.async_api import async_playwright
import trafilatura
import logging
from typing import Set, Dict, List
import json
from datetime import datetime
from dotenv import load_dotenv

# Charger les variables d'environnement depuis .env
load_dotenv()

# ==================== CONFIGURATION ====================
# Vous pouvez modifier ces valeurs directement ici ou via le fichier .env

# URL de départ (obligatoire)
BASE_URL = os.getenv('BASE_URL', 'https://example.com')

# Paramètres de crawling
MAX_DEPTH = int(os.getenv('MAX_DEPTH', '3'))
MAX_PAGES = int(os.getenv('MAX_PAGES', '100'))
OUTPUT_FILE = os.getenv('OUTPUT_FILE', 'extracted_content.txt')

# Paramètres Playwright
HEADLESS = os.getenv('HEADLESS', 'True').lower() == 'true'
VIEWPORT_WIDTH = int(os.getenv('VIEWPORT_WIDTH', '1920'))
VIEWPORT_HEIGHT = int(os.getenv('VIEWPORT_HEIGHT', '1080'))
USER_AGENT = os.getenv('USER_AGENT', 'Mozilla/5.0 (Windows NT 10.0; Win64; x64) AppleWebKit/537.36 (KHTML, like Gecko) Chrome/91.0.4472.124 Safari/537.36')

# Paramètres de comportement
REQUEST_DELAY = float(os.getenv('REQUEST_DELAY', '1.0'))  # en secondes
TIMEOUT = int(os.getenv('TIMEOUT', '30000'))  # en millisecondes
WAIT_FOR_JS = int(os.getenv('WAIT_FOR_JS', '2000'))  # attente pour JS en ms

# Patterns d'exclusion (séparés par des virgules dans .env)
EXCLUDE_EXTENSIONS = os.getenv('EXCLUDE_EXTENSIONS', 'pdf,jpg,jpeg,png,gif,svg,zip,rar,tar,gz,mp4,mp3,avi,mov').split(',')
EXCLUDE_PATHS = os.getenv('EXCLUDE_PATHS', 'api,ajax,search,login,signin,register,signup,admin').split(',')

# Trafilatura settings
EXTRACT_LINKS = os.getenv('EXTRACT_LINKS', 'False').lower() == 'true'
EXTRACT_IMAGES = os.getenv('EXTRACT_IMAGES', 'False').lower() == 'true'
# ========================================================

# Configuration du logging
logging.basicConfig(
    level=logging.INFO,
    format='%(asctime)s - %(levelname)s - %(message)s'
)
logger = logging.getLogger(__name__)

class WebsiteCrawler:
    def __init__(self):
        """
        Initialise le crawler avec les paramètres de configuration
        """
        self.base_url = BASE_URL.rstrip('/')
        if not self.base_url.startswith(('http://', 'https://')):
            self.base_url = 'https://' + self.base_url
            
        self.base_domain = urlparse(self.base_url).netloc
        self.max_depth = MAX_DEPTH
        self.max_pages = MAX_PAGES
        self.output_file = OUTPUT_FILE
        
        # Vérification de l'URL
        if self.base_url == 'https://example.com':
            logger.error("Veuillez configurer BASE_URL dans le fichier .env ou modifier la constante")
            logger.info("Exemple de fichier .env :")
            logger.info("BASE_URL=https://mon-site.com")
            logger.info("MAX_DEPTH=2")
            logger.info("MAX_PAGES=50")
            exit(1)
        
        # Structures pour suivre les URLs visitées
        self.visited_urls: Set[str] = set()
        self.urls_to_visit: List[Dict] = []  # Chaque élément: {'url': url, 'depth': depth}
        self.extracted_content: Dict[str, Dict] = {}
        
        # Compilation des patterns regex pour filtrage
        self.exclude_patterns = []
        
        # Patterns d'extensions
        if EXCLUDE_EXTENSIONS:
            ext_pattern = r'\.(' + '|'.join(re.escape(ext.strip()) for ext in EXCLUDE_EXTENSIONS if ext.strip()) + ')$'
            self.exclude_patterns.append(re.compile(ext_pattern, re.I))
        
        # Patterns de chemins
        if EXCLUDE_PATHS:
            for path in EXCLUDE_PATHS:
                if path.strip():
                    path_pattern = r'/' + re.escape(path.strip()) + r'/'
                    self.exclude_patterns.append(re.compile(path_pattern, re.I))
        
        logger.info(f"Configuration chargée:")
        logger.info(f"  URL de départ: {self.base_url}")
        logger.info(f"  Profondeur max: {self.max_depth}")
        logger.info(f"  Pages max: {self.max_pages}")
        logger.info(f"  Fichier de sortie: {self.output_file}")
        logger.info(f"  Mode headless: {HEADLESS}")
        
    def should_crawl(self, url: str) -> bool:
        """
        Détermine si une URL doit être crawlée
        
        Args:
            url: URL à vérifier
            
        Returns:
            bool: True si l'URL peut être crawlée
        """
        parsed = urlparse(url)
        
        # Vérifier le domaine
        if parsed.netloc != self.base_domain:
            return False
            
        # Vérifier les patterns exclus
        for pattern in self.exclude_patterns:
            if pattern.search(url):
                logger.debug(f"URL exclue par pattern: {url}")
                return False
                
        # Éviter les ancres et fragments
        if parsed.fragment:
            # On enlève le fragment pour éviter les doublons
            url_without_fragment = url.split('#')[0]
            if url_without_fragment in self.visited_urls:
                return False
                
        # Vérifier les paramètres de query communs (comme pour les sessions)
        if parsed.query:
            query_lower = parsed.query.lower()
            excluded_params = ['session', 'token', 'auth', 'key', 'password']
            if any(param in query_lower for param in excluded_params):
                logger.debug(f"URL exclue pour paramètres: {url}")
                return False
                
        return True
    
    def extract_links(self, html: str, base_url: str) -> Set[str]:
        """
        Extrait les liens d'une page HTML
        
        Args:
            html: Contenu HTML
            base_url: URL de base pour résoudre les liens relatifs
            
        Returns:
            Set des URLs absolues
        """
        links = set()
        
        # Pattern amélioré pour extraire les href
        href_pattern = re.compile(r'href\s*=\s*["\']([^"\']+)["\']', re.I)
        
        for match in href_pattern.finditer(html):
            link = match.group(1).strip()
            
            # Ignorer les liens vides, javascript:, mailto:, etc.
            if not link or link.startswith(('#', 'javascript:', 'mailto:', 'tel:', 'data:', 'file:')):
                continue
                
            # Convertir en URL absolue
            absolute_url = urljoin(base_url, link)
            
            # Nettoyer l'URL (retirer les fragments)
            absolute_url = absolute_url.split('#')[0]
            
            if self.should_crawl(absolute_url):
                links.add(absolute_url)
                
        return links
    
    async def extract_page_content(self, page, url: str) -> Dict:
        """
        Extrait le contenu d'une page
        
        Args:
            page: Page Playwright
            url: URL de la page
            
        Returns:
            Dict avec le contenu extrait
        """
        try:
            await page.goto(url, wait_until='networkidle', timeout=TIMEOUT)
            
            # Attendre pour le chargement des contenus dynamiques
            await page.wait_for_timeout(WAIT_FOR_JS)
            
            # Récupérer le HTML
            html = await page.content()
            
            # Extraire le contenu avec Trafilatura
            extracted = trafilatura.extract(
                html,
                output_format='json',
                include_links=EXTRACT_LINKS,
                include_images=EXTRACT_IMAGES,
                no_fallback=False
            )
            
            if extracted:
                data = json.loads(extracted)
                content = {
                    'url': url,
                    'title': data.get('title', ''),
                    'content': data.get('text', ''),
                    'excerpt': data.get('excerpt', ''),
                    'date': data.get('date', ''),
                    'author': data.get('author', ''),
                    'language': data.get('language', ''),
                    'page_title': await page.title(),
                    'timestamp': datetime.now().isoformat()
                }
            else:
                # Fallback: récupérer le texte directement avec plusieurs stratégies
                content_text = await page.evaluate("""
                    () => {
                        // Stratégies d'extraction de contenu principal
                        const extractionStrategies = [
                            // Essayer de trouver l'élément main ou article
                            () => {
                                const main = document.querySelector('main, article, [role="main"]');
                                if (main) return main.innerText.trim();
                                return null;
                            },
                            
                            // Chercher par classes communes
                            () => {
                                const selectors = [
                                    '.content', '.post-content', '.article-content',
                                    '.entry-content', '.post-body', '.article-body',
                                    '.main-content', '#content'
                                ];
                                
                                for (const selector of selectors) {
                                    const element = document.querySelector(selector);
                                    if (element && element.innerText.trim().length > 100) {
                                        return element.innerText.trim();
                                    }
                                }
                                return null;
                            },
                            
                            // Algorithme simple de détection de contenu principal
                            () => {
                                // Compter les mots dans chaque élément
                                const elements = document.querySelectorAll('p, div, section, article');
                                let bestElement = null;
                                let maxWordCount = 0;
                                
                                elements.forEach(el => {
                                    const text = el.innerText.trim();
                                    const wordCount = text.split(/\\s+/).length;
                                    
                                    // Filtrer les éléments trop courts ou trop longs
                                    if (wordCount > 50 && wordCount < 5000 && wordCount > maxWordCount) {
                                        const style = window.getComputedStyle(el);
                                        // Vérifier que l'élément est visible
                                        if (style.display !== 'none' && style.visibility !== 'hidden') {
                                            bestElement = el;
                                            maxWordCount = wordCount;
                                        }
                                    }
                                });
                                
                                return bestElement ? bestElement.innerText.trim() : null;
                            },
                            
                            // Dernier recours: body sans scripts et menus
                            () => {
                                const body = document.body.cloneNode(true);
                                // Supprimer les éléments non désirés
                                const toRemove = body.querySelectorAll('script, style, nav, header, footer, aside, iframe, form');
                                toRemove.forEach(el => el.remove());
                                return body.innerText.trim();
                            }
                        ];
                        
                        // Essayer chaque stratégie
                        for (const strategy of extractionStrategies) {
                            try {
                                const result = strategy();
                                if (result && result.length > 100) {
                                    return result;
                                }
                            } catch (e) {
                                console.warn('Erreur dans la stratégie d\'extraction:', e);
                            }
                        }
                        
                        return document.body.innerText.trim();
                    }
                """)
                
                # Récupérer le titre de la page
                page_title = await page.title()
                
                content = {
                    'url': url,
                    'title': page_title,
                    'content': content_text,
                    'excerpt': content_text[:200] + '...' if len(content_text) > 200 else content_text,
                    'date': '',
                    'author': '',
                    'language': 'fr',  # Par défaut en français
                    'page_title': page_title,
                    'timestamp': datetime.now().isoformat()
                }
            
            # Extraire les liens pour le crawling récursif
            links = self.extract_links(html, url)
            
            logger.info(f"✓ Page extraite: {url} ({len(content['content'])} caractères, {len(links)} liens trouvés)")
            
            return {
                'content': content,
                'links': links
            }
            
        except Exception as e:
            logger.error(f"✗ Erreur lors de l'extraction de {url}: {str(e)}")
            return {
                'content': {
                    'url': url,
                    'title': 'ERROR',
                    'content': f'Erreur lors de l\'extraction: {str(e)}',
                    'excerpt': '',
                    'date': '',
                    'author': '',
                    'language': '',
                    'page_title': '',
                    'timestamp': datetime.now().isoformat()
                },
                'links': set()
            }
    
    async def crawl(self):
        """
        Lance le crawling récursif
        """
        logger.info("=" * 60)
        logger.info(f"Début du crawling de {self.base_url}")
        logger.info(f"Profondeur max: {self.max_depth} | Pages max: {self.max_pages}")
        logger.info("=" * 60)
        
        async with async_playwright() as p:
            # Lancer le navigateur
            browser = await p.chromium.launch(headless=HEADLESS)
            context = await browser.new_context(
                viewport={'width': VIEWPORT_WIDTH, 'height': VIEWPORT_HEIGHT},
                user_agent=USER_AGENT,
                # Désactiver les images pour accélérer
                bypass_csp=True
            )
            
            # Ajouter l'URL de départ
            self.urls_to_visit.append({'url': self.base_url, 'depth': 0})
            
            pages_crawled = 0
            
            while self.urls_to_visit and pages_crawled < self.max_pages:
                # Prendre la prochaine URL
                current = self.urls_to_visit.pop(0)
                url = current['url']
                depth = current['depth']
                
                # Vérifier si déjà visité
                if url in self.visited_urls:
                    continue
                    
                # Vérifier la profondeur
                if depth > self.max_depth:
                    continue
                
                logger.info(f"[{pages_crawled+1}/{self.max_pages}] Profondeur {depth}: {url}")
                
                # Créer une nouvelle page
                page = await context.new_page()
                
                # Extraire le contenu
                result = await self.extract_page_content(page, url)
                
                # Fermer la page
                await page.close()
                
                # Marquer comme visité
                self.visited_urls.add(url)
                pages_crawled += 1
                
                # Stocker le contenu
                self.extracted_content[url] = result['content']
                
                # Ajouter les nouveaux liens à visiter
                if depth < self.max_depth:
                    for link in result['links']:
                        if (link not in self.visited_urls and 
                            not any(item['url'] == link for item in self.urls_to_visit)):
                            self.urls_to_visit.append({'url': link, 'depth': depth + 1})
                
                # Pause pour être gentil avec le serveur
                await asyncio.sleep(REQUEST_DELAY)
            
            # Fermer le navigateur
            await browser.close()
            
            # Sauvegarder les résultats
            self.save_results()
            
            logger.info("=" * 60)
            logger.info(f"Crawling terminé avec succès!")
            logger.info(f"Pages crawléées: {pages_crawled}")
            logger.info(f"Contenu extrait: {sum(len(c['content']) for c in self.extracted_content.values())} caractères")
            logger.info("=" * 60)
    
    def save_results(self):
        """
        Sauvegarde le contenu extrait dans un fichier texte formaté pour les LLM
        """
        # Créer le dossier de sortie si nécessaire
        os.makedirs(os.path.dirname(os.path.abspath(self.output_file)), exist_ok=True)
        
        # Sauvegarde en texte pour les LLM
        with open(self.output_file, 'w', encoding='utf-8') as f:
            f.write(f"# Extrait du site: {self.base_url}\n")
            f.write(f"# Date du crawling: {datetime.now().strftime('%Y-%m-%d %H:%M:%S')}\n")
            f.write(f"# Nombre de pages: {len(self.extracted_content)}\n")
            f.write("=" * 80 + "\n\n")
            
            for url, content in self.extracted_content.items():
                f.write(f"## URL: {content['url']}\n")
                f.write(f"### Titre: {content['title']}\n")
                if content['date']:
                    f.write(f"Date: {content['date']}\n")
                if content['author']:
                    f.write(f"Auteur: {content['author']}\n")
                if content['language']:
                    f.write(f"Langue: {content['language']}\n")
                f.write(f"Extrait: {content['excerpt']}\n")
                f.write("-" * 40 + "\n")
                f.write(f"{content['content']}\n")
                f.write("\n" + "=" * 80 + "\n\n")
        
        # Sauvegarder aussi en JSON pour une réutilisation facile
        json_file = self.output_file.replace('.txt', '.json')
        if json_file == self.output_file:
            json_file = self.output_file + '.json'
            
        with open(json_file, 'w', encoding='utf-8') as f:
            json.dump(self.extracted_content, f, ensure_ascii=False, indent=2)
        
        # Sauvegarder les métadonnées
        metadata = {
            'base_url': self.base_url,
            'base_domain': self.base_domain,
            'total_pages': len(self.extracted_content),
            'crawl_date': datetime.now().isoformat(),
            'max_depth': self.max_depth,
            'max_pages': self.max_pages,
            'config': {
                'headless': HEADLESS,
                'request_delay': REQUEST_DELAY,
                'timeout': TIMEOUT
            },
            'visited_urls': list(self.visited_urls),
            'stats': {
                'total_characters': sum(len(c['content']) for c in self.extracted_content.values()),
                'avg_characters_per_page': sum(len(c['content']) for c in self.extracted_content.values()) / max(1, len(self.extracted_content))
            }
        }
        
        metadata_file = self.output_file.replace('.txt', '_metadata.json')
        if metadata_file == self.output_file:
            metadata_file = self.output_file + '_metadata.json'
            
        with open(metadata_file, 'w', encoding='utf-8') as f:
            json.dump(metadata, f, ensure_ascii=False, indent=2)
        
        logger.info(f"✓ Contenu sauvegardé dans: {self.output_file}")
        logger.info(f"✓ JSON sauvegardé dans: {json_file}")
        logger.info(f"✓ Métadonnées sauvegardées dans: {metadata_file}")

async def main():
    """
    Fonction principale
    """
    # Afficher la configuration actuelle
    print("\n" + "="*60)
    print("WEBSITE CRAWLER - Configuration")
    print("="*60)
    print(f"URL: {BASE_URL}")
    print(f"Profondeur: {MAX_DEPTH}")
    print(f"Pages max: {MAX_PAGES}")
    print(f"Sortie: {OUTPUT_FILE}")
    print(f"Mode headless: {HEADLESS}")
    print("="*60 + "\n")
    
    # Demander confirmation si en mode interactif
    if not HEADLESS or os.getenv('AUTO_CONFIRM', 'False').lower() == 'true':
        confirm = input("Lancer le crawling ? (o/N): ").strip().lower()
        if confirm not in ['o', 'oui', 'y', 'yes']:
            print("Annulé.")
            return
    
    # Créer et lancer le crawler
    crawler = WebsiteCrawler()
    await crawler.crawl()

if __name__ == "__main__":
    asyncio.run(main())