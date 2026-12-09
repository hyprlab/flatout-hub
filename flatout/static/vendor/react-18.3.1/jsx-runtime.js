// react/jsx-runtime on top of the production build's createElement: the
// automatic runtime passes children inside props, which createElement takes.
const React = window.React;
export const Fragment = React.Fragment;
export function jsx(type, props, key) {
    return React.createElement(type, key === undefined ? props : {...props, key});
}
export const jsxs = jsx;
