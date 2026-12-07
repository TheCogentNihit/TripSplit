const menu = document.querySelector('.landing-menu');
const avatar = menu.querySelector('summary img');
const changeButton = menu.querySelector('[data-profile-change]');
const resetButton = menu.querySelector('[data-profile-reset]');
const picker = menu.querySelector('[data-profile-file]');
const status = menu.querySelector('[data-profile-status]');
const storageKey = 'tripsplit.profile-image';
const defaultImage = avatar.getAttribute('src');
const acceptedTypes = new Set(picker.accept.split(','));
const maxFileSize = 8 * 1024 * 1024;
const imageSize = 192;
let saving = false;

function showImage(image) {
  const isCustom = image && /^data:image\/(webp|png);base64,/.test(image);
  avatar.src = isCustom ? image : defaultImage;
  resetButton.hidden = !isCustom;
}

async function cropImage(file) {
  const bitmap = await createImageBitmap(file);
  try {
    const side = Math.min(bitmap.width, bitmap.height);
    const canvas = document.createElement('canvas');
    canvas.width = canvas.height = imageSize;
    canvas.getContext('2d').drawImage(
      bitmap, (bitmap.width - side) / 2, (bitmap.height - side) / 2, side, side,
      0, 0, imageSize, imageSize,
    );
    return canvas.toDataURL('image/webp', .88);
  } finally {
    bitmap.close();
  }
}

try {
  showImage(localStorage.getItem(storageKey));
} catch {
  // Keep the site's default when browser storage is disabled.
}

changeButton.hidden = false;
changeButton.addEventListener('click', () => {
  if (!saving) picker.click();
});

picker.addEventListener('change', async () => {
  const file = picker.files[0];
  picker.value = '';
  if (!file || saving) return;
  if (!acceptedTypes.has(file.type) || file.size > maxFileSize) {
    status.textContent = 'Choose a JPG, PNG, or WebP image up to 8 MB.';
    return;
  }

  saving = true;
  status.textContent = 'Preparing image…';
  try {
    const image = await cropImage(file);
    try {
      localStorage.setItem(storageKey, image);
    } catch {
      status.textContent = 'Your browser couldn’t save the image.';
      return;
    }
    showImage(image);
    status.textContent = 'Profile image saved in this browser.';
  } catch {
    status.textContent = 'This image couldn’t be read. Choose another file.';
  } finally {
    saving = false;
  }
});

resetButton.addEventListener('click', () => {
  if (saving) return;
  try {
    localStorage.removeItem(storageKey);
  } catch {
    status.textContent = 'Your browser couldn’t reset the image.';
    return;
  }
  if (document.activeElement === resetButton) changeButton.focus();
  showImage(null);
  status.textContent = 'Default profile image restored.';
});

window.addEventListener('storage', (event) => {
  if (event.storageArea === localStorage && (event.key === storageKey || event.key === null)) {
    showImage(event.newValue);
  }
});
