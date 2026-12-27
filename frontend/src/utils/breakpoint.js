/**
 * 6.9.63 P2：统一断点约定。
 *
 * 移动端 = 视口宽度 <= 768px（与各组件 @media (max-width: 768px) 完全一致）。
 * CSS 媒体查询无法读取变量，因此组件内统一写 768px；JS 侧判断统一走本模块，
 * 禁止再出现 600/480/767 等散落阈值。
 */
export const MOBILE_BREAKPOINT = 768
export const MOBILE_MEDIA_QUERY = `(max-width: ${MOBILE_BREAKPOINT}px)`

export function isMobileWidth(width) {
  return Number(width) <= MOBILE_BREAKPOINT
}

export function isMobileViewport() {
  if (typeof window === 'undefined') return false
  if (typeof window.matchMedia === 'function') {
    return window.matchMedia(MOBILE_MEDIA_QUERY).matches
  }
  return window.innerWidth <= MOBILE_BREAKPOINT
}
