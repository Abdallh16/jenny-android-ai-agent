// Entry del bundle che finisce in `android/app/src/main/res/raw/browser_lib.js`.
//
// Il motore di pagina di Kira gira dentro la WebView del telefono: non c'e' un
// bundler a runtime, quindi queste tre librerie vengono compilate qui una volta
// e il risultato e' committato. Ricostruirlo: `scripts/vendor_browser_lib.sh`.
//
// Perche' queste tre, e non altre:
// - dom-accessibility-api (MIT): nome accessibile e ruolo secondo la spec ARIA.
//   E' lo stesso codice su cui gira Testing Library; sostituisce la nostra
//   euristica sul nome, che sbagliava con aria-labelledby, label nascoste e
//   testo negli slot dei componenti.
// - @medv/finder (MIT): il selettore CSS piu' corto che identifica un elemento.
//   Serve a ritrovare un elemento il cui ref e' invecchiato, invece di
//   arrendersi e chiedere un altro snapshot.
// - text-field-edit (MIT): scrive in un campo passando dal pipeline di editing
//   della pagina (`execCommand('insertText')`), quindi React/Vue controllati,
//   ProseMirror, Lexical e Quill vedono una modifica vera. Assegnare `el.value`
//   li lascia invariati: e' il difetto del 07/12 su Google AI Studio.
//
// Licenze e versioni esatte stanno nel banner in testa al file generato.

import { computeAccessibleName, getRole, isDisabled as accessibleIsDisabled } from 'dom-accessibility-api';
import { finder } from '@medv/finder';
import textFieldEdit from 'text-field-edit';

window.__kiraLib = {
  computeAccessibleName,
  getRole,
  accessibleIsDisabled,
  finder,
  setFieldText: textFieldEdit.set,
  insertText: textFieldEdit.insert,
  getFieldSelection: textFieldEdit.getSelection,
};
