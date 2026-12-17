// Use the actual mobile disclosure, rather than force-clicking hidden controls.
async function revealAccountControl(page,selector){
 const control=page.locator(selector);await control.waitFor({state:'attached'});
 if(await control.isVisible())return control;
 const avatar=page.locator('.app-avatar-button');
 if(!await avatar.isVisible()){
  const back=page.locator('[data-operator-back]');
  if(await back.isVisible())await back.click();
 }
 await avatar.waitFor({state:'visible'});
 if(await avatar.getAttribute('aria-expanded')!=='true')await avatar.click();
 await control.waitFor({state:'visible'});return control;
}
async function selectAppLanguage(page,value){
 const control=page.locator('[data-app-language]');
 await control.waitFor({state:'attached'});
 if(await control.isVisible()){await control.selectOption(value);return;}
 // Locale setup for unrelated views. The profile navigation tests exercise
 // changing language through the visible Companies control itself.
 await page.evaluate(value=>window.tenantI18n.setLanguage(value),value);
}
module.exports={revealAccountControl,selectAppLanguage};
