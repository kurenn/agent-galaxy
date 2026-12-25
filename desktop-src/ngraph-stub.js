// Stands in for ngraph.forcelayout and ngraph.graph. They serve only forceEngine 'ngraph', which the
// galaxy never selects, and ngraph.forcelayout builds functions from strings, which the Hermes
// catalog refuses.
export default function () {
  throw new Error('ngraph layout not bundled')
}
