// What dashboard/dist/index.js takes from its page, supplied for the desktop app. build.mjs imports
// these in place of the HOST block there. All module-local: nothing is put on window.
import { createElement, useEffect, useRef, useState } from 'react'

export const SDK = { React: { createElement }, hooks: { useState, useEffect, useRef }, desktop: true }

export let Galaxy = null
export function register(component) {
  Galaxy = component
}

// Bundled, but evaluated on first use: three and 3d-force-graph touch window and document as they
// load. The bundler turns this import() into a plain promise; none is left in plugin.js.
export function loadLib() {
  return import('./libs.js').then(({ ForceGraph3D, ...THREE }) => [ForceGraph3D, THREE])
}
