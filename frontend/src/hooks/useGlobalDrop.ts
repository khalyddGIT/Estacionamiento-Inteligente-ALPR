import { useEffect, useRef, useState } from 'react'

export type DropMode = 'single' | 'batch' | 'video'

/**
 * Global window-wide drag & drop for files. Only the active view reacts,
 * so drops can land anywhere on the page.
 */
export function useGlobalDrop(mode: DropMode, active: boolean, onFiles: (files: File[]) => void) {
  const [dragging, setDragging] = useState(false)
  const onFilesRef = useRef(onFiles)
  const activeRef = useRef(active)
  const depthRef = useRef(0)

  onFilesRef.current = onFiles
  activeRef.current = active

  useEffect(() => {
    void mode
    const hasFiles = (e: DragEvent) => Array.from(e.dataTransfer?.types ?? []).includes('Files')

    const handleEnter = (e: DragEvent) => {
      if (!activeRef.current || !hasFiles(e)) return
      e.preventDefault()
      depthRef.current += 1
      setDragging(true)
    }
    const handleOver = (e: DragEvent) => {
      if (!activeRef.current || !hasFiles(e)) return
      e.preventDefault()
    }
    const handleLeave = () => {
      if (!activeRef.current) return
      if (depthRef.current > 0) depthRef.current -= 1
      if (depthRef.current === 0) setDragging(false)
    }
    const handleDrop = (e: DragEvent) => {
      if (!activeRef.current) return
      depthRef.current = 0
      setDragging(false)
      const files = Array.from(e.dataTransfer?.files ?? [])
      if (!files.length) return
      e.preventDefault()
      onFilesRef.current(files)
    }
    const handleEnd = () => {
      depthRef.current = 0
      setDragging(false)
    }

    window.addEventListener('dragenter', handleEnter)
    window.addEventListener('dragover', handleOver)
    window.addEventListener('dragleave', handleLeave)
    window.addEventListener('drop', handleDrop)
    window.addEventListener('dragend', handleEnd)

    return () => {
      window.removeEventListener('dragenter', handleEnter)
      window.removeEventListener('dragover', handleOver)
      window.removeEventListener('dragleave', handleLeave)
      window.removeEventListener('drop', handleDrop)
      window.removeEventListener('dragend', handleEnd)
    }
  }, [mode])

  useEffect(() => {
    if (!active) {
      depthRef.current = 0
      setDragging(false)
    }
  }, [active])

  return dragging
}
