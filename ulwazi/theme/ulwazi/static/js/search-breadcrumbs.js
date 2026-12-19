/**
 * Adds breadcrumb navigation to Sphinx search results
 * This extends the default searchtools.js functionality
 */

(function() {
  'use strict';

  // Rendered by search.html: {root: url, pages: {docName: {url, parents}}},
  // with every URL relative to the docs root.
  const map = window.SEARCH_BREADCRUMB_MAP || {};
  const pages = map.pages || {};

  // Docnames by URL path, built on first use.
  let docNamesByPath;

  /**
   * Resolve a URL from the breadcrumb map, which is relative to the docs root
   * @param {string} url - A page URL from SEARCH_BREADCRUMB_MAP
   * @returns {string} - The URL relative to the search page
   */
  function fromContentRoot(url) {
    return (document.documentElement.dataset.content_root || '') + url;
  }

  /**
   * Get the path of a URL, without its query string and fragment
   * @param {string} url - An absolute URL or one relative to the page
   * @returns {string} - The URL path
   */
  function pathOf(url) {
    return new URL(url, document.baseURI).pathname;
  }

  /**
   * Find the docname of a search result link from the page URLs in the map
   * @param {string} href - The result link's href
   * @returns {string|undefined} - The docname, if the link is a page in the map
   */
  function docNameFromHref(href) {
    if (!docNamesByPath) {
      docNamesByPath = new Map(
        Object.entries(pages).map(([docName, page]) => [pathOf(fromContentRoot(page.url)), docName])
      );
    }
    return docNamesByPath.get(pathOf(href));
  }

  /**
   * Generate breadcrumb HTML from navigation path
   * @param {string|undefined} docName - The document name (e.g., "content/myst-cheat-sheet")
   * @returns {HTMLElement} - The breadcrumb element
   */
  function createBreadcrumb(docName) {
    const breadcrumbNav = document.createElement('nav');
    breadcrumbNav.className = 'search-result-breadcrumb';
    breadcrumbNav.setAttribute('aria-label', 'Result location');

    const breadcrumbList = document.createElement('ol');
    breadcrumbList.className = 'search-breadcrumb-list';

    // Always add home link first
    const homeLi = document.createElement('li');
    homeLi.className = 'search-breadcrumb-item';
    const homeLink = document.createElement('a');
    homeLink.href = fromContentRoot(map.root || '');
    homeLink.textContent = 'Home';
    homeLi.appendChild(homeLink);
    breadcrumbList.appendChild(homeLi);

    const page = Object.hasOwn(pages, docName) ? pages[docName] : undefined;
    (page ? page.parents : []).forEach((item) => {
      const li = document.createElement('li');
      li.className = 'search-breadcrumb-item';
      // A folder without an index page has no page to link to.
      let label;
      if (item.url === null) {
        label = document.createElement('span');
      } else {
        label = document.createElement('a');
        label.href = fromContentRoot(item.url);
      }
      label.textContent = item.title;
      li.appendChild(label);
      breadcrumbList.appendChild(li);
    });

    // Add final separator after the last breadcrumb item
    const separatorLi = document.createElement('li');
    separatorLi.className = 'search-breadcrumb-item search-breadcrumb-separator-final';
    separatorLi.textContent = '›';
    separatorLi.setAttribute('aria-hidden', 'true');
    breadcrumbList.appendChild(separatorLi);

    breadcrumbNav.appendChild(breadcrumbList);
    return breadcrumbNav;
  }

  /**
   * Override the _displayItem function to include breadcrumbs
   */
  function initSearchBreadcrumbs() {
    // Wait for _displayItem to be defined
    if (typeof window._displayItem === 'undefined') {
      // Check if Search.performSearch exists instead
      if (typeof Search !== 'undefined' && typeof Search.performSearch !== 'undefined') {
        // Sphinx search is loaded, but _displayItem isn't exposed globally
        // We need to override it differently
        overrideSearchDisplay();
      } else {
        setTimeout(initSearchBreadcrumbs, 100);
      }
      return;
    }

    // Store the original function
    const original_displayItem = window._displayItem;

    window._displayItem = function(item, searchTerms, highlightTerms) {
      const docBuilder = DOCUMENTATION_OPTIONS.BUILDER;
      const docFileSuffix = DOCUMENTATION_OPTIONS.FILE_SUFFIX;
      const docLinkSuffix = DOCUMENTATION_OPTIONS.LINK_SUFFIX;
      const showSearchSummary = DOCUMENTATION_OPTIONS.SHOW_SEARCH_SUMMARY;
      const contentRoot = document.documentElement.dataset.content_root;

      const [docName, title, anchor, descr, score, _filename] = item;

      let listItem = document.createElement("li");
      let requestUrl;
      let linkUrl;
      
      if (docBuilder === "dirhtml") {
        let dirname = docName + "/";
        if (dirname.match(/\/index\/$/))
          dirname = dirname.substring(0, dirname.length - 6);
        else if (dirname === "index/") dirname = "";
        requestUrl = contentRoot + dirname;
        linkUrl = requestUrl;
      } else {
        requestUrl = contentRoot + docName + docFileSuffix;
        linkUrl = docName + docLinkSuffix;
      }
      
      // Create breadcrumb (above the title)
      listItem.appendChild(createBreadcrumb(docName));
      
      // Create the main link
      let linkEl = listItem.appendChild(document.createElement("a"));
      linkEl.href = linkUrl + anchor;
      linkEl.dataset.score = score;
      linkEl.innerHTML = title;
      if (anchor) {
        // If there's an anchor, add the heading reference
        const headingText = anchor.replace('#', '');
        if (headingText) {
          const headingSpan = document.createElement("span");
          headingSpan.className = "search-result-heading";
          headingSpan.textContent = " › " + decodeURIComponent(headingText).replace(/-/g, ' ');
          linkEl.appendChild(headingSpan);
        }
      }
      
      // Add description if present
      if (descr) {
        listItem.appendChild(document.createElement("span")).innerHTML =
          " (" + descr + ")";
        if (typeof SPHINX_HIGHLIGHT_ENABLED !== 'undefined' && SPHINX_HIGHLIGHT_ENABLED)
          highlightTerms.forEach((term) => _highlightText(listItem, term, "highlighted"));
      }
      else if (showSearchSummary)
        fetch(requestUrl)
          .then((responseData) => responseData.text())
          .then((data) => {
            if (data)
              listItem.appendChild(
                Search.makeSearchSummary(data, searchTerms, anchor)
              );
            if (typeof SPHINX_HIGHLIGHT_ENABLED !== 'undefined' && SPHINX_HIGHLIGHT_ENABLED)
              highlightTerms.forEach((term) => _highlightText(listItem, term, "highlighted"));
          });
      
      Search.output.appendChild(listItem);
    };
  }

  /**
   * Alternative method to override search display by monkeypatching Search object
   */
  function overrideSearchDisplay() {
    if (typeof Search === 'undefined' || typeof Search.performSearch === 'undefined') {
      setTimeout(overrideSearchDisplay, 100);
      return;
    }

    // Store original performSearch. This wrapper must be installed before
    // Sphinx's DOMContentLoaded handler starts the first query.
    const originalPerformSearch = Search.performSearch;
    let observer;
    
    // Override performSearch to inject our custom display logic
    Search.performSearch = function(query) {
      const results = document.getElementById('search-results');
      if (observer) observer.disconnect();
      // Watch for results added after searchindex.js finishes loading.
      function addBreadcrumbsToResults() {
        const results = document.querySelectorAll('#search-results ul.search > li');
        results.forEach(listItem => {
          // Check if breadcrumb already added
          if (listItem.querySelector('.search-result-breadcrumb')) {
            return;
          }
          
          const link = listItem.querySelector('a');
          if (!link) return;
          
          const href = link.getAttribute('href');
          if (!href) return;
          
          listItem.insertBefore(createBreadcrumb(docNameFromHref(href)), link);
        });
      }
      observer = new MutationObserver(addBreadcrumbsToResults);
      observer.observe(results, { childList: true, subtree: true });
      originalPerformSearch.call(this, query);
      addBreadcrumbsToResults();
    };
  }

  // Sphinx registered its own DOM-ready handler when searchtools.js loaded.
  // Intercept now, before that handler issues the initial query.
  initSearchBreadcrumbs();
})();
