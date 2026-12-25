const studioDataNode = document.getElementById('studioData');
window.__INITIAL_APPS__ = studioDataNode
  ? JSON.parse(studioDataNode.textContent || '{\"apps\":[]}')
  : { apps: [] };
const cardList = [...document.querySelectorAll('.tool-card')];
const cards = new Map(cardList.map(card => [card.dataset.slug, card]));
const grid = document.getElementById('grid');
const summary = document.getElementById('summary');
const studioSearch = document.getElementById('studioSearch');
const activeDivider = document.getElementById('activeDivider');
const inactiveDivider = document.getElementById('inactiveDivider');
const detailModal = document.getElementById('detailModal');
const detailVisual = document.getElementById('detailVisual');
const detailLogo = document.getElementById('detailLogo');
const detailPhotos = document.getElementById('detailPhotos');
const detailPhotoViewer = document.getElementById('detailPhotoViewer');
const detailPhotoViewerImage = document.getElementById('detailPhotoViewerImage');
const detailPhotoViewerLabel = document.getElementById('detailPhotoViewerLabel');
const detailPhotoViewerClose = document.getElementById('detailPhotoViewerClose');
const detailTitle = document.getElementById('detailTitle');
const detailTitleText = document.getElementById('detailTitleText');
const detailKind = document.getElementById('detailKind');
const detailStatus = document.getElementById('detailStatus');
const detailNote = document.getElementById('detailNote');
const detailDescription = document.getElementById('detailDescription');
const detailDiagnostic = document.getElementById('detailDiagnostic');
const detailGroup = document.getElementById('detailGroup');
const detailEndpoint = document.getElementById('detailEndpoint');
const detailCompletion = document.getElementById('detailCompletion');
const detailUpdated = document.getElementById('detailUpdated');
const detailRole = document.getElementById('detailRole');
const detailChipCloud = document.getElementById('detailChipCloud');
const detailLaunch = document.getElementById('detailLaunch');
const detailDeployment = document.getElementById('detailDeployment');
const detailStar = document.getElementById('detailStar');
const detailActivity = document.getElementById('detailActivity');
const detailDocs = document.getElementById('detailDocs');
const detailDocDownload = document.getElementById('detailDocDownload');
const detailPdf = document.getElementById('detailPdf');
const detailFolder = document.getElementById('detailFolder');
const detailLogs = document.getElementById('detailLogs');
const detailStop = document.getElementById('detailStop');
const detailRename = document.getElementById('detailRename');
const detailRenameRow = document.getElementById('detailRenameRow');
const detailRenameToggle = document.getElementById('detailRenameToggle');
const detailRenameSave = document.getElementById('detailRenameSave');
const detailRenameCancel = document.getElementById('detailRenameCancel');
const docViewer = document.getElementById('docViewer');
const docContent = document.getElementById('docContent');
const docClose = document.getElementById('docClose');
const pinStorageKey = 'projectStudioPinnedTools';
const activityStorageKey = 'projectStudioActivityGroups';
const orderStorageKey = 'projectStudioManualOrder';
const completionStorageKey = 'projectStudioCompletionScores';
const nameStorageKey = 'projectStudioRenamedTools';
const versionStorageKey = 'projectStudioSelectedVersions';
const lastOpenedStorageKey = 'projectStudioLastOpened';
const manualGroups = ['active:pinned', 'active:unpinned', 'inactive:pinned', 'inactive:unpinned'];
let selectedDetailCard = null;
let detailMediaKey = '';
function loadActivityGroups() {
  try {
    const parsed = JSON.parse(window.studioPreferences.getItem(activityStorageKey) || '{}');
    return parsed && typeof parsed === 'object' && !Array.isArray(parsed) ? parsed : {};
  } catch (error) {
    return {};
  }
}
function loadManualOrder() {
  try {
    const parsed = JSON.parse(window.studioPreferences.getItem(orderStorageKey) || '{}');
    return Object.fromEntries(manualGroups.map(group => {
      if (Array.isArray(parsed[group])) return [group, parsed[group]];
      if (group === 'active:pinned' && Array.isArray(parsed.pinned)) return [group, parsed.pinned];
      if (group === 'active:unpinned' && Array.isArray(parsed.unpinned)) return [group, parsed.unpinned];
      return [group, []];
    }));
  } catch (error) {
    return Object.fromEntries(manualGroups.map(group => [group, []]));
  }
}
function loadCompletionScores() {
  try {
    const parsed = JSON.parse(window.studioPreferences.getItem(completionStorageKey) || '{}');
    return parsed && typeof parsed === 'object' && !Array.isArray(parsed) ? parsed : {};
  } catch (error) {
    return {};
  }
}
function loadRenames() {
  try {
    const parsed = JSON.parse(window.studioPreferences.getItem(nameStorageKey) || '{}');
    return parsed && typeof parsed === 'object' && !Array.isArray(parsed) ? parsed : {};
  } catch (error) {
    return {};
  }
}


function loadLastOpened() {
  try {
    const parsed = JSON.parse(window.studioPreferences.getItem(lastOpenedStorageKey) || '{}');
    return parsed && typeof parsed === 'object' && !Array.isArray(parsed) ? parsed : {};
  } catch (error) {
    return {};
  }
}


function loadSelectedVersions() {
  try {
    const parsed = JSON.parse(window.studioPreferences.getItem(versionStorageKey) || '{}');
    return parsed && typeof parsed === 'object' && !Array.isArray(parsed) ? parsed : {};
  } catch (error) {
    return {};
  }
}

const RECENT_REORDER_DELAY_MS = 12000;

const state = {
  filterTags: [],
  query: '',
  sort: 'modified',
  sortDirection: -1,
  pins: new Set(JSON.parse(window.studioPreferences.getItem(pinStorageKey) || '[]')),
  activity: loadActivityGroups(),
  manualOrder: loadManualOrder(),
  completion: loadCompletionScores(),
  names: loadRenames(),
  lastOpened: loadLastOpened(),
  versions: loadSelectedVersions(),
  deferRecentReorderUntil: 0,
  frozenRecentOrders: null,
};
const dragState = {
  card: null,
  preview: null,
  pointerId: null,
  pointerX: 0,
  pointerY: 0,
  startX: 0,
  startY: 0,
  offsetX: 0,
  offsetY: 0,
  moved: false,
  frame: null,
  target: null,
  afterTarget: false,
  dropActivity: null,
  noopDrop: false,
  dropLine: null,
  layoutRects: [],
};
let detailReturnFocus = null;

function savePins() {
  window.studioPreferences.setItem(pinStorageKey, JSON.stringify([...state.pins]));
}

function saveActivityGroups() {
  window.studioPreferences.setItem(activityStorageKey, JSON.stringify(state.activity));
}

function saveManualOrder() {
  window.studioPreferences.setItem(orderStorageKey, JSON.stringify(state.manualOrder));
}

function saveCompletionScores() {
  window.studioPreferences.setItem(completionStorageKey, JSON.stringify(state.completion));
}

function saveRenames() {
  window.studioPreferences.setItem(nameStorageKey, JSON.stringify(state.names));
}


function saveLastOpened() {
  window.studioPreferences.setItem(lastOpenedStorageKey, JSON.stringify(state.lastOpened));
}


function saveSelectedVersions() {
  window.studioPreferences.setItem(versionStorageKey, JSON.stringify(state.versions));
}
