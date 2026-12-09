// React 18.3.1 for the blog editor (Ghost's Koenig), as a module: the
// production build is loaded first as a classic script and sets window.React.
const React = window.React;
export default React;
export const {
    Children, Component, Fragment, Profiler, PureComponent, StrictMode, Suspense, cloneElement, createContext,
    createElement, createRef, forwardRef, isValidElement, lazy, memo, startTransition, useCallback, useContext,
    useDebugValue, useDeferredValue, useEffect, useId, useImperativeHandle, useInsertionEffect, useLayoutEffect,
    useMemo, useReducer, useRef, useState, useSyncExternalStore, useTransition, version
} = React;
